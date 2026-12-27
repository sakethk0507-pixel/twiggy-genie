"""User-isolated shopping cart service with row locking and policy enforcement."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, PolicyViolationError, ResourceNotFoundError
from app.models import Cart, CartItem, Dish, Restaurant, UserProfile
from app.schemas.cart import CartItemResponse, CartResponse, CartRestaurantInfo
from app.services.policy import (
    ensure_restaurant_open,
    evaluate_restaurant_availability,
    round_money,
    validate_dish_compatibility,
)

MAX_ITEM_QUANTITY = 50


def get_or_lock_cart(session: Session, user_id: UUID, *, for_update: bool = False) -> Cart:
    """Fetch the authenticated user's cart, optionally acquiring a FOR UPDATE row lock."""
    stmt = select(Cart).where(Cart.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    cart = session.scalar(stmt)
    if cart is not None:
        return cart

    # Defensive fallback if a user record was inserted without a cart.
    new_cart = Cart(user_id=user_id, restaurant_id=None, version=1)
    try:
        session.add(new_cart)
        session.flush()
        return new_cart
    except IntegrityError:
        session.rollback()
        cart = session.scalar(stmt)
        if cart is None:
            raise
        return cart


def _get_profile(session: Session, user_id: UUID) -> UserProfile:
    profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
    if profile is None:
        raise ResourceNotFoundError("User profile not found.")
    return profile


def _build_cart_response(
    session: Session,
    cart: Cart,
    *,
    now_utc: datetime | None = None,
) -> CartResponse:
    rows = session.execute(
        select(CartItem, Dish)
        .join(Dish, CartItem.dish_id == Dish.id)
        .where(CartItem.cart_id == cart.id)
        .order_by(CartItem.created_at.asc(), CartItem.id.asc())
    ).all()

    restaurant_info: CartRestaurantInfo | None = None
    if cart.restaurant_id is not None:
        restaurant = session.get(Restaurant, cart.restaurant_id)
        if restaurant is not None:
            is_currently_open, _ = evaluate_restaurant_availability(restaurant, now_utc=now_utc)
            restaurant_info = CartRestaurantInfo(
                id=restaurant.id,
                name=restaurant.name,
                city=restaurant.city,
                cuisine=restaurant.cuisine,
                is_open=restaurant.is_open,
                is_currently_open=is_currently_open,
                open_hours=restaurant.open_hours,
            )

    items: list[CartItemResponse] = []
    subtotal = Decimal("0.00")
    total_qty = 0
    for cart_item, dish in rows:
        unit_price = round_money(dish.price)
        line_total = round_money(unit_price * cart_item.quantity)
        subtotal += line_total
        total_qty += cart_item.quantity
        items.append(
            CartItemResponse(
                id=cart_item.id,
                dish_id=dish.id,
                name=dish.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=list(dish.allergens),
                unit_price=unit_price,
                quantity=cart_item.quantity,
                line_total=line_total,
            )
        )

    return CartResponse(
        id=cart.id,
        version=cart.version,
        restaurant=restaurant_info,
        items=items,
        item_count=total_qty,
        subtotal=round_money(subtotal),
    )


def get_cart(
    session: Session,
    user_id: UUID,
    *,
    now_utc: datetime | None = None,
) -> CartResponse:
    """Return the authenticated user's active cart."""
    cart = get_or_lock_cart(session, user_id, for_update=False)
    return _build_cart_response(session, cart, now_utc=now_utc)


def select_cart_restaurant(
    session: Session,
    user_id: UUID,
    restaurant_id: str,
    *,
    now_utc: datetime | None = None,
) -> CartResponse:
    """Explicitly set the cart's restaurant; refuses to silently clear existing items."""
    try:
        cart = get_or_lock_cart(session, user_id, for_update=True)
        restaurant = session.get(Restaurant, restaurant_id)
        if restaurant is None:
            raise ResourceNotFoundError(f"Restaurant '{restaurant_id}' not found.")
        ensure_restaurant_open(restaurant, now_utc=now_utc)

        existing_items = session.scalar(
            select(CartItem.id).where(CartItem.cart_id == cart.id).limit(1)
        )
        if (
            existing_items is not None
            and cart.restaurant_id is not None
            and cart.restaurant_id != restaurant.id
        ):
            raise ConflictError(
                f"Cart already contains items from restaurant '{cart.restaurant_id}'. "
                "Clear the cart explicitly before switching restaurants."
            )

        if cart.restaurant_id != restaurant.id:
            cart.restaurant_id = restaurant.id
            cart.version += 1

        session.commit()
        return _build_cart_response(session, cart, now_utc=now_utc)
    except Exception:
        session.rollback()
        raise


def add_cart_item(
    session: Session,
    user_id: UUID,
    dish_id: str,
    quantity: int,
    *,
    expected_restaurant_id: str | None = None,
    now_utc: datetime | None = None,
) -> CartResponse:
    """Add or increment a dish after enforcing ownership, availability, diet, and allergens."""
    try:
        cart = get_or_lock_cart(session, user_id, for_update=True)
        profile = _get_profile(session, user_id)

        dish = session.get(Dish, dish_id)
        if dish is None:
            raise ResourceNotFoundError(f"Dish '{dish_id}' not found.")

        if expected_restaurant_id is not None and dish.restaurant_id != expected_restaurant_id:
            raise PolicyViolationError(
                f"Dish '{dish.id}' does not belong to restaurant '{expected_restaurant_id}'."
            )

        restaurant = session.get(Restaurant, dish.restaurant_id)
        if restaurant is None:
            raise ResourceNotFoundError(f"Restaurant '{dish.restaurant_id}' not found.")

        ensure_restaurant_open(restaurant, now_utc=now_utc)
        validate_dish_compatibility(dish, profile)

        existing_any = session.scalar(
            select(CartItem.id).where(CartItem.cart_id == cart.id).limit(1)
        )
        if cart.restaurant_id is not None and cart.restaurant_id != restaurant.id:
            if existing_any is not None:
                raise ConflictError(
                    f"Cart already contains items from restaurant '{cart.restaurant_id}'. "
                    "Clear the cart explicitly before adding dishes from another restaurant."
                )

        existing_item = session.scalar(
            select(CartItem).where(
                CartItem.cart_id == cart.id,
                CartItem.dish_id == dish.id,
            )
        )
        if existing_item is not None:
            new_qty = existing_item.quantity + quantity
            if new_qty > MAX_ITEM_QUANTITY:
                raise PolicyViolationError(
                    f"Quantity for dish '{dish.name}' ({dish.id}) cannot exceed {MAX_ITEM_QUANTITY}."
                )
            existing_item.quantity = new_qty
        else:
            session.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))

        cart.restaurant_id = restaurant.id
        cart.version += 1
        session.commit()
        return _build_cart_response(session, cart, now_utc=now_utc)
    except Exception:
        session.rollback()
        raise


def update_cart_item(
    session: Session,
    user_id: UUID,
    cart_item_id: UUID,
    quantity: int,
    *,
    now_utc: datetime | None = None,
) -> CartResponse:
    """Update quantity of an owned cart item and increment cart version."""
    try:
        cart = get_or_lock_cart(session, user_id, for_update=True)
        profile = _get_profile(session, user_id)

        cart_item = session.scalar(
            select(CartItem).where(
                CartItem.id == cart_item_id,
                CartItem.cart_id == cart.id,
            )
        )
        if cart_item is None:
            raise ResourceNotFoundError("Cart item not found.")

        dish = session.get(Dish, cart_item.dish_id)
        if dish is None:
            raise ResourceNotFoundError(f"Dish '{cart_item.dish_id}' not found.")
        restaurant = session.get(Restaurant, dish.restaurant_id)
        if restaurant is None:
            raise ResourceNotFoundError(f"Restaurant '{dish.restaurant_id}' not found.")

        ensure_restaurant_open(restaurant, now_utc=now_utc)
        validate_dish_compatibility(dish, profile)

        cart_item.quantity = quantity
        cart.version += 1
        session.commit()
        return _build_cart_response(session, cart, now_utc=now_utc)
    except Exception:
        session.rollback()
        raise


def remove_cart_item(
    session: Session,
    user_id: UUID,
    cart_item_id: UUID,
    *,
    now_utc: datetime | None = None,
) -> CartResponse:
    """Remove an owned cart item, clear restaurant when cart empties, and increment version."""
    try:
        cart = get_or_lock_cart(session, user_id, for_update=True)
        cart_item = session.scalar(
            select(CartItem).where(
                CartItem.id == cart_item_id,
                CartItem.cart_id == cart.id,
            )
        )
        if cart_item is None:
            raise ResourceNotFoundError("Cart item not found.")

        session.delete(cart_item)
        session.flush()

        remaining = session.scalar(
            select(CartItem.id).where(CartItem.cart_id == cart.id).limit(1)
        )
        if remaining is None:
            cart.restaurant_id = None

        cart.version += 1
        session.commit()
        return _build_cart_response(session, cart, now_utc=now_utc)
    except Exception:
        session.rollback()
        raise


def clear_cart(
    session: Session,
    user_id: UUID,
    *,
    now_utc: datetime | None = None,
) -> CartResponse:
    """Remove all items from the user's cart, reset restaurant_id, and increment version."""
    try:
        cart = get_or_lock_cart(session, user_id, for_update=True)
        session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        cart.version += 1
        session.commit()
        return _build_cart_response(session, cart, now_utc=now_utc)
    except Exception:
        session.rollback()
        raise
