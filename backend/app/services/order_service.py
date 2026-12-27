"""Order preview, atomic confirmation-gated placement, tracking, cancellation, and lifecycle."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import hashlib
import json
from typing import Any
from uuid import UUID

from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import (
    ConflictError,
    PolicyViolationError,
    ResourceNotFoundError,
)
from app.models import (
    CANCELLABLE_ORDER_STATUSES,
    ORDER_PROGRESS_TRANSITIONS,
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatus,
    Restaurant,
    UserAddress,
    UserProfile,
)
from app.schemas.order import (
    OrderDeliveryAddress,
    OrderItemResponse,
    OrderPreviewItem,
    OrderPreviewResponse,
    OrderPreviewRestaurant,
    OrderResponse,
    OrderTrackingResponse,
)
from app.services.cart_service import get_or_lock_cart
from app.services.policy import (
    ETA_DISCLAIMER,
    as_utc,
    calculate_totals,
    ensure_restaurant_open,
    estimate_eta_minutes,
    evaluate_restaurant_availability,
    round_money,
    validate_dish_compatibility,
)


def _get_profile(session: Session, user_id: UUID) -> UserProfile:
    profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
    if profile is None:
        raise ResourceNotFoundError("User profile not found.")
    return profile


def _resolve_address(
    session: Session,
    user_id: UUID,
    address_id: UUID | None,
) -> UserAddress:
    if address_id is not None:
        address = session.scalar(
            select(UserAddress).where(
                UserAddress.id == address_id,
                UserAddress.user_id == user_id,
            )
        )
        if address is None:
            raise ResourceNotFoundError("Delivery address not found.")
    else:
        address = session.scalar(
            select(UserAddress).where(
                UserAddress.user_id == user_id,
                UserAddress.is_default.is_(True),
            )
        )
        if address is None:
            raise PolicyViolationError(
                "No delivery address selected and no default address is configured."
            )

    if not (-90.0 <= address.lat <= 90.0 and -180.0 <= address.lng <= 180.0):
        raise PolicyViolationError("Delivery address has invalid coordinates.")
    return address


def _load_cart_items(session: Session, cart_id: UUID) -> list[tuple[CartItem, Dish]]:
    rows = session.execute(
        select(CartItem, Dish)
        .join(Dish, CartItem.dish_id == Dish.id)
        .where(CartItem.cart_id == cart_id)
        .order_by(CartItem.dish_id.asc())
    ).all()
    return [(item, dish) for item, dish in rows]


def _address_snapshot(address: UserAddress) -> dict[str, Any]:
    return {
        "id": str(address.id),
        "label": address.label,
        "address_line": address.address_line,
        "city": address.city,
        "postal_code": address.postal_code,
        "lat": address.lat,
        "lng": address.lng,
    }


def _canonical_coord(value: float) -> str:
    """Lossless deterministic serialization for IEEE 754 double-precision coordinates.

    Python's `repr(float)` emits the shortest round-trip decimal representation, so
    every distinct stored `double precision` / `REAL` coordinate produces a unique
    canonical string (normalizing -0.0 to 0.0).
    """
    normalized = float(value)
    return "0.0" if normalized == 0.0 else repr(normalized)


def _canonical_address_payload(address: UserAddress) -> dict[str, Any]:
    """Deterministic delivery address representation for canonical snapshot hashing."""
    return {
        "id": str(address.id),
        "label": address.label,
        "address_line": address.address_line,
        "city": address.city,
        "postal_code": address.postal_code,
        "lat": _canonical_coord(address.lat),
        "lng": _canonical_coord(address.lng),
    }


def _build_canonical_snapshot(
    *,
    restaurant: Restaurant,
    address: UserAddress,
    cart_version: int,
    item_pairs: list[tuple[CartItem, Dish]],
) -> tuple[dict[str, Any], str, Decimal, Decimal, Decimal, Decimal, int]:
    """Compute authoritative Decimal totals and SHA-256 hash of canonical snapshot."""
    sorted_pairs = sorted(item_pairs, key=lambda pair: pair[0].dish_id)
    items_payload: list[dict[str, Any]] = []
    subtotal = Decimal("0.00")
    max_prep = 1

    for cart_item, dish in sorted_pairs:
        unit_price = round_money(dish.price)
        line_total = round_money(unit_price * cart_item.quantity)
        subtotal += line_total
        if dish.prep_minutes > max_prep:
            max_prep = dish.prep_minutes
        items_payload.append(
            {
                "dish_id": dish.id,
                "dish_name": dish.name,
                "quantity": cart_item.quantity,
                "unit_price": f"{unit_price:.2f}",
                "line_total": f"{line_total:.2f}",
            }
        )

    subtotal = round_money(subtotal)
    delivery_fee, tax, total_amount = calculate_totals(subtotal)
    snapshot = {
        "restaurant_id": restaurant.id,
        "delivery_address": _canonical_address_payload(address),
        "cart_version": cart_version,
        "items": items_payload,
        "subtotal": f"{subtotal:.2f}",
        "delivery_fee": f"{delivery_fee:.2f}",
        "tax": f"{tax:.2f}",
        "total_amount": f"{total_amount:.2f}",
    }
    canonical_json = json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")
    snapshot_hash = hashlib.sha256(canonical_json).hexdigest()
    return snapshot, snapshot_hash, subtotal, delivery_fee, tax, total_amount, max_prep


def _validate_cart_contents(
    *,
    cart: Cart,
    restaurant: Restaurant | None,
    item_pairs: list[tuple[CartItem, Dish]],
    profile: UserProfile,
    now_utc: datetime,
) -> Restaurant:
    if not item_pairs or cart.restaurant_id is None:
        raise PolicyViolationError("Cart is empty.")
    if restaurant is None:
        raise ResourceNotFoundError(f"Restaurant '{cart.restaurant_id}' not found.")
    ensure_restaurant_open(restaurant, now_utc=now_utc)
    for _cart_item, dish in item_pairs:
        if dish.restaurant_id != restaurant.id:
            raise ConflictError(
                f"Dish '{dish.id}' does not belong to cart restaurant '{restaurant.id}'."
            )
        validate_dish_compatibility(dish, profile)
    return restaurant


def _to_order_response(session: Session, order: Order) -> OrderResponse:
    restaurant = session.get(Restaurant, order.restaurant_id)
    items = session.scalars(
        select(OrderItem)
        .where(OrderItem.order_id == order.id)
        .order_by(OrderItem.dish_id.asc())
    ).all()
    return OrderResponse(
        id=order.id,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant.name if restaurant is not None else order.restaurant_id,
        status=OrderStatus(order.status),
        subtotal=round_money(order.subtotal),
        delivery_fee=round_money(order.delivery_fee),
        tax=round_money(order.tax),
        total_amount=round_money(order.total_amount),
        eta_minutes=order.eta_minutes,
        eta_note=ETA_DISCLAIMER,
        delivery_address_snapshot=dict(order.delivery_address_snapshot),
        items=[
            OrderItemResponse(
                id=item.id,
                dish_id=item.dish_id,
                dish_name_snapshot=item.dish_name_snapshot,
                unit_price=round_money(item.unit_price),
                quantity=item.quantity,
                line_total=round_money(item.line_total),
            )
            for item in items
        ],
        cancel_reason=order.cancel_reason,
        placed_at=as_utc(order.placed_at),
        cancelled_at=as_utc(order.cancelled_at) if order.cancelled_at is not None else None,
        updated_at=as_utc(order.updated_at),
    )


def preview_order(
    session: Session,
    user_id: UUID,
    *,
    address_id: UUID | None = None,
    confirm_high_value: bool = False,
    high_value_challenge_id: UUID | None = None,
    now_utc: datetime | None = None,
) -> OrderPreviewResponse:
    """Validate cart, calculate authoritative totals/ETA, and enforce 2-step HV confirmation."""
    settings = get_settings()
    now = as_utc(now_utc or datetime.now(UTC))

    if high_value_challenge_id is not None and not confirm_high_value:
        raise PolicyViolationError(
            "confirm_high_value must be true when submitting a high_value_challenge_id."
        )

    try:
        # Consistent lock order: Cart -> OrderConfirmation (prevents deadlocks).
        cart = get_or_lock_cart(session, user_id, for_update=True)
        item_pairs = _load_cart_items(session, cart.id)
        profile = _get_profile(session, user_id)
        restaurant = (
            session.get(Restaurant, cart.restaurant_id)
            if cart.restaurant_id is not None
            else None
        )
        restaurant = _validate_cart_contents(
            cart=cart,
            restaurant=restaurant,
            item_pairs=item_pairs,
            profile=profile,
            now_utc=now,
        )
        address = _resolve_address(session, user_id, address_id)

        (
            snapshot,
            snapshot_hash,
            subtotal,
            delivery_fee,
            tax,
            total_amount,
            max_prep,
        ) = _build_canonical_snapshot(
            restaurant=restaurant,
            address=address,
            cart_version=cart.version,
            item_pairs=item_pairs,
        )
        eta_minutes, distance_km = estimate_eta_minutes(
            max_prep_minutes=max_prep,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            address_lat=address.lat,
            address_lng=address.lng,
        )

        threshold = round_money(settings.high_value_reconfirm_threshold)
        # Strictly greater than ₹2,000.00 requires server-enforced two-step confirmation.
        requires_high_value = total_amount > threshold

        confirmation_id: UUID | None = None
        returned_challenge_id: UUID | None = None
        expires_at: datetime | None = None
        high_value_confirmed = False

        if high_value_challenge_id is not None:
            # STEP 2: validate and promote an existing pending high-value challenge.
            challenge = session.scalar(
                select(OrderConfirmation)
                .where(
                    OrderConfirmation.id == high_value_challenge_id,
                    OrderConfirmation.user_id == user_id,
                )
                .with_for_update()
            )
            if challenge is None:
                raise ResourceNotFoundError("High-value challenge not found.")
            if not challenge.requires_high_value_reconfirmation:
                raise ConflictError("Provided ID is not a pending high-value challenge.")
            if challenge.consumed_at is not None:
                raise ConflictError("High-value challenge has already been used.")
            if challenge.high_value_confirmed_at is not None:
                raise ConflictError("High-value challenge has already been confirmed.")
            if as_utc(challenge.expires_at) <= now:
                raise ConflictError(
                    "High-value challenge has expired. Please request a new preview."
                )
            if challenge.cart_id != cart.id or cart.version != challenge.cart_version:
                raise ConflictError(
                    "Cart changed since the initial preview. Please request a new preview."
                )
            if (
                challenge.address_id != address.id
                or snapshot_hash != challenge.cart_snapshot_hash
                or total_amount != round_money(challenge.quoted_total)
                or not requires_high_value
            ):
                raise ConflictError(
                    "Order details, prices, or address changed since the initial preview. "
                    "Please request a new preview."
                )

            expires_at = now + timedelta(seconds=settings.order_confirmation_ttl_seconds)
            promoted = session.execute(
                update(OrderConfirmation)
                .where(
                    OrderConfirmation.id == challenge.id,
                    OrderConfirmation.user_id == user_id,
                    OrderConfirmation.requires_high_value_reconfirmation.is_(True),
                    OrderConfirmation.high_value_confirmed_at.is_(None),
                    OrderConfirmation.consumed_at.is_(None),
                    OrderConfirmation.expires_at > now,
                )
                .values(high_value_confirmed_at=now, expires_at=expires_at)
                .execution_options(synchronize_session=False)
            )
            if promoted.rowcount != 1:
                raise ConflictError(
                    "High-value challenge has expired or has already been confirmed."
                )
            session.commit()
            confirmation_id = challenge.id
            high_value_confirmed = True
        elif requires_high_value and confirm_high_value:
            # Block single-call bypass: caller must first obtain a challenge ID.
            raise ConflictError(
                "Orders above the high-value threshold require an initial preview first. "
                "Omit confirm_high_value to obtain a high_value_challenge_id."
            )
        elif requires_high_value and not confirm_high_value:
            # STEP 1: issue a non-orderable pending challenge (high_value_confirmed_at=NULL).
            expires_at = now + timedelta(seconds=settings.order_confirmation_ttl_seconds)
            challenge = OrderConfirmation(
                user_id=user_id,
                cart_id=cart.id,
                address_id=address.id,
                cart_version=cart.version,
                cart_snapshot=snapshot,
                cart_snapshot_hash=snapshot_hash,
                quoted_total=total_amount,
                requires_high_value_reconfirmation=True,
                high_value_confirmed_at=None,
                expires_at=expires_at,
                consumed_at=None,
            )
            session.add(challenge)
            session.commit()
            returned_challenge_id = challenge.id
        else:
            # Standard order (total <= threshold, including exact ₹2,000.00).
            expires_at = now + timedelta(seconds=settings.order_confirmation_ttl_seconds)
            confirmation = OrderConfirmation(
                user_id=user_id,
                cart_id=cart.id,
                address_id=address.id,
                cart_version=cart.version,
                cart_snapshot=snapshot,
                cart_snapshot_hash=snapshot_hash,
                quoted_total=total_amount,
                requires_high_value_reconfirmation=False,
                high_value_confirmed_at=None,
                expires_at=expires_at,
                consumed_at=None,
            )
            session.add(confirmation)
            session.commit()
            confirmation_id = confirmation.id

        is_currently_open, _ = evaluate_restaurant_availability(restaurant, now_utc=now)
        return OrderPreviewResponse(
            confirmation_id=confirmation_id,
            high_value_challenge_id=returned_challenge_id,
            cart_version=cart.version,
            restaurant=OrderPreviewRestaurant(
                id=restaurant.id,
                name=restaurant.name,
                city=restaurant.city,
                cuisine=restaurant.cuisine,
                open_hours=restaurant.open_hours,
                is_currently_open=is_currently_open,
            ),
            items=[
                OrderPreviewItem(
                    dish_id=dish.id,
                    dish_name=dish.name,
                    quantity=cart_item.quantity,
                    unit_price=round_money(dish.price),
                    line_total=round_money(round_money(dish.price) * cart_item.quantity),
                )
                for cart_item, dish in sorted(item_pairs, key=lambda p: p[0].dish_id)
            ],
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            tax=tax,
            total_amount=total_amount,
            delivery_address=OrderDeliveryAddress(
                id=address.id,
                label=address.label,
                address_line=address.address_line,
                city=address.city,
                postal_code=address.postal_code,
                lat=address.lat,
                lng=address.lng,
            ),
            estimated_eta_minutes=eta_minutes,
            estimated_distance_km=distance_km,
            eta_note=ETA_DISCLAIMER,
            expires_at=expires_at,
            requires_high_value_confirmation=requires_high_value,
            high_value_confirmed=high_value_confirmed,
            high_value_threshold=threshold,
        )
    except Exception:
        session.rollback()
        raise


def place_order(
    session: Session,
    user_id: UUID,
    confirmation_id: UUID,
    *,
    now_utc: datetime | None = None,
) -> OrderResponse:
    """Atomically validate confirmation, consume it, create Order + OrderItems, and clear Cart."""
    settings = get_settings()
    now = as_utc(now_utc or datetime.now(UTC))

    try:
        # Strict lock order: Cart -> OrderConfirmation (prevents deadlocks).
        cart = get_or_lock_cart(session, user_id, for_update=True)
        confirmation = session.scalar(
            select(OrderConfirmation)
            .where(
                OrderConfirmation.id == confirmation_id,
                OrderConfirmation.user_id == user_id,
            )
            .with_for_update()
        )
        if confirmation is None:
            raise ResourceNotFoundError("Order confirmation not found.")

        if confirmation.consumed_at is not None:
            raise ConflictError("Order confirmation has already been used.")
        if (
            confirmation.requires_high_value_reconfirmation
            and confirmation.high_value_confirmed_at is None
        ):
            raise ConflictError(
                "Pending high-value challenge cannot be used to place an order. "
                "Complete the second preview step with confirm_high_value=true."
            )
        if as_utc(confirmation.expires_at) <= now:
            raise ConflictError("Order confirmation has expired. Please preview again.")

        existing_order_id = session.scalar(
            select(Order.id).where(Order.confirmation_id == confirmation.id)
        )
        if existing_order_id is not None:
            raise ConflictError("Order confirmation has already been used to place an order.")

        if confirmation.cart_id != cart.id or cart.version != confirmation.cart_version:
            raise ConflictError(
                "Cart has changed since preview. Please preview your order again."
            )

        item_pairs = _load_cart_items(session, cart.id)
        profile = _get_profile(session, user_id)
        restaurant = (
            session.get(Restaurant, cart.restaurant_id)
            if cart.restaurant_id is not None
            else None
        )
        restaurant = _validate_cart_contents(
            cart=cart,
            restaurant=restaurant,
            item_pairs=item_pairs,
            profile=profile,
            now_utc=now,
        )
        address = _resolve_address(session, user_id, confirmation.address_id)

        (
            _snapshot,
            recomputed_hash,
            subtotal,
            delivery_fee,
            tax,
            total_amount,
            max_prep,
        ) = _build_canonical_snapshot(
            restaurant=restaurant,
            address=address,
            cart_version=cart.version,
            item_pairs=item_pairs,
        )
        if recomputed_hash != confirmation.cart_snapshot_hash or total_amount != round_money(
            confirmation.quoted_total
        ):
            raise ConflictError(
                "Cart contents or prices changed since preview. Please preview your order again."
            )

        threshold = round_money(settings.high_value_reconfirm_threshold)
        if total_amount > threshold and not (
            confirmation.requires_high_value_reconfirmation
            and confirmation.high_value_confirmed_at is not None
        ):
            raise ConflictError(
                "Orders above the high-value threshold require explicit reconfirmation via preview."
            )

        eta_minutes, _distance_km = estimate_eta_minutes(
            max_prep_minutes=max_prep,
            restaurant_lat=restaurant.lat,
            restaurant_lng=restaurant.lng,
            address_lat=address.lat,
            address_lng=address.lng,
        )

        # Atomic conditional consume prevents double-use even under concurrent retries.
        # synchronize_session=False avoids SQLite naive/aware Python-side evaluator mismatch.
        consumed = session.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.id == confirmation.id,
                OrderConfirmation.user_id == user_id,
                OrderConfirmation.consumed_at.is_(None),
                OrderConfirmation.expires_at > now,
                or_(
                    OrderConfirmation.requires_high_value_reconfirmation.is_(False),
                    OrderConfirmation.high_value_confirmed_at.is_not(None),
                ),
            )
            .values(consumed_at=now)
            .execution_options(synchronize_session=False)
        )
        if consumed.rowcount != 1:
            raise ConflictError("Order confirmation has expired or has already been used.")

        order = Order(
            user_id=user_id,
            restaurant_id=restaurant.id,
            address_id=address.id,
            delivery_address_snapshot=_address_snapshot(address),
            confirmation_id=confirmation.id,
            status=OrderStatus.PLACED.value,
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            tax=tax,
            total_amount=total_amount,
            eta_minutes=eta_minutes,
            placed_at=now,
        )
        session.add(order)
        session.flush()

        for cart_item, dish in sorted(item_pairs, key=lambda pair: pair[0].dish_id):
            unit_price = round_money(dish.price)
            session.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=dish.id,
                    dish_name_snapshot=dish.name,
                    unit_price=unit_price,
                    quantity=cart_item.quantity,
                    line_total=round_money(unit_price * cart_item.quantity),
                )
            )

        session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        cart.version += 1

        session.commit()
        return _to_order_response(session, order)
    except IntegrityError as exc:
        session.rollback()
        orig_msg = str(getattr(exc, "orig", exc)).lower()
        constraint_name = getattr(getattr(getattr(exc, "orig", None), "diag", None), "constraint_name", None)
        if constraint_name == "uq_orders_confirmation_id" or "orders.confirmation_id" in orig_msg or "uq_orders_confirmation_id" in orig_msg:
            raise ConflictError("Order confirmation has already been used to place an order.") from exc
        raise
    except Exception:
        session.rollback()
        raise


def list_orders(session: Session, user_id: UUID) -> list[OrderResponse]:
    """List orders belonging strictly to the authenticated user, newest first."""
    orders = session.scalars(
        select(Order)
        .where(Order.user_id == user_id)
        .order_by(Order.placed_at.desc(), Order.id.asc())
    ).all()
    return [_to_order_response(session, order) for order in orders]


def _get_owned_order(
    session: Session,
    user_id: UUID,
    order_id: UUID,
    *,
    for_update: bool = False,
) -> Order:
    stmt = select(Order).where(Order.id == order_id, Order.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    order = session.scalar(stmt)
    if order is None:
        raise ResourceNotFoundError("Order not found.")
    return order


def get_order(session: Session, user_id: UUID, order_id: UUID) -> OrderResponse:
    """Retrieve a single order owned by the authenticated user."""
    order = _get_owned_order(session, user_id, order_id)
    return _to_order_response(session, order)


def track_order(session: Session, user_id: UUID, order_id: UUID) -> OrderTrackingResponse:
    """Return tracking status, next valid transition, and cancellation eligibility."""
    order = _get_owned_order(session, user_id, order_id)
    current = OrderStatus(order.status)
    allowed_next = ORDER_PROGRESS_TRANSITIONS[current]
    next_status = next(iter(allowed_next), None)
    restaurant = session.get(Restaurant, order.restaurant_id)
    return OrderTrackingResponse(
        order_id=order.id,
        status=current,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant.name if restaurant is not None else order.restaurant_id,
        eta_minutes=order.eta_minutes,
        eta_note=ETA_DISCLAIMER,
        can_cancel=current in CANCELLABLE_ORDER_STATUSES,
        next_status=next_status,
        placed_at=as_utc(order.placed_at),
        cancelled_at=as_utc(order.cancelled_at) if order.cancelled_at is not None else None,
        updated_at=as_utc(order.updated_at),
    )


def cancel_order(
    session: Session,
    user_id: UUID,
    order_id: UUID,
    reason: str | None = None,
    *,
    now_utc: datetime | None = None,
) -> OrderResponse:
    """Cancel an owned order only when in PLACED or ACCEPTED state."""
    now = as_utc(now_utc or datetime.now(UTC))
    try:
        order = _get_owned_order(session, user_id, order_id, for_update=True)
        current = OrderStatus(order.status)
        if current not in CANCELLABLE_ORDER_STATUSES:
            raise ConflictError(
                f"Order cannot be cancelled from status '{current.value}'. "
                "Cancellation is only permitted in PLACED or ACCEPTED status."
            )

        order.status = OrderStatus.CANCELLED.value
        order.cancelled_at = now
        order.cancel_reason = reason.strip() if reason and reason.strip() else None
        session.commit()
        return _to_order_response(session, order)
    except Exception:
        session.rollback()
        raise


def advance_order_status(
    session: Session,
    user_id: UUID,
    order_id: UUID,
) -> OrderResponse:
    """Advance an order to its next single valid lifecycle state (dev/eval simulator)."""
    try:
        order = _get_owned_order(session, user_id, order_id, for_update=True)
        current = OrderStatus(order.status)
        allowed_next = ORDER_PROGRESS_TRANSITIONS[current]
        if not allowed_next:
            raise ConflictError(
                f"Order in terminal status '{current.value}' cannot transition further."
            )
        next_status = next(iter(allowed_next))
        order.status = next_status.value
        session.commit()
        return _to_order_response(session, order)
    except Exception:
        session.rollback()
        raise
