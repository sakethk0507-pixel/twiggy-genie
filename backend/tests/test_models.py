"""Schema, relationship, foreign key, and constraint tests for all 10 ORM models."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import hashlib
import json

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import (
    CANCELLABLE_ORDER_STATUSES,
    ORDER_PROGRESS_TRANSITIONS,
    Cart,
    CartItem,
    DietType,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatus,
    Restaurant,
    User,
    UserAddress,
    UserProfile,
)


def _make_user(session: Session, email: str = "alice@example.com") -> User:
    user = User(
        email=email,
        full_name="Alice",
        hashed_password="hashed-placeholder-value",
    )
    session.add(user)
    session.flush()
    return user


def _make_address(
    session: Session,
    user: User,
    *,
    label: str = "Home",
    is_default: bool = True,
) -> UserAddress:
    address = UserAddress(
        user_id=user.id,
        label=label,
        address_line="12 MG Road",
        city="Bengaluru",
        postal_code="560001",
        lat=12.9716,
        lng=77.5946,
        is_default=is_default,
    )
    session.add(address)
    session.flush()
    return address


def _make_restaurant(
    session: Session,
    restaurant_id: str = "R001",
    *,
    price_band: int = 2,
    is_open: bool = True,
    description: str = "South Indian favourites in Bengaluru, cooked fresh.",
) -> Restaurant:
    restaurant = Restaurant(
        id=restaurant_id,
        name="Chaat Hub 1",
        city="Bengaluru",
        cuisine="South Indian",
        description=description,
        lat=13.04221,
        lng=77.61355,
        rating=Decimal("4.7"),
        open_hours="10:00-23:00",
        is_open=is_open,
        price_band=price_band,
    )
    session.add(restaurant)
    session.flush()
    return restaurant


def _make_dish(
    session: Session,
    restaurant: Restaurant,
    dish_id: str = "D0001",
    *,
    name: str = "Masala Dosa",
    veg_type: str = "veg",
    spice_level: int = 3,
    price: Decimal = Decimal("250.00"),
) -> Dish:
    dish = Dish(
        id=dish_id,
        restaurant_id=restaurant.id,
        name=name,
        veg_type=veg_type,
        jain_friendly=False,
        spice_level=spice_level,
        allergens=[],
        price=price,
        prep_minutes=15,
        rating=Decimal("4.2"),
    )
    session.add(dish)
    session.flush()
    return dish


def _snapshot_hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _make_confirmation(
    session: Session,
    *,
    user: User,
    cart: Cart,
    address: UserAddress,
    quoted_total: Decimal = Decimal("280.00"),
    requires_high_value: bool = False,
    high_value_confirmed_at: datetime | None = None,
    snapshot_hash: str | None = None,
) -> OrderConfirmation:
    snapshot = {"cart_version": cart.version, "total": str(quoted_total), "items": []}
    confirmation = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        address_id=address.id,
        cart_version=cart.version,
        cart_snapshot=snapshot,
        cart_snapshot_hash=snapshot_hash or _snapshot_hash(snapshot),
        quoted_total=quoted_total,
        requires_high_value_reconfirmation=requires_high_value,
        high_value_confirmed_at=high_value_confirmed_at,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    session.add(confirmation)
    session.flush()
    return confirmation


def test_metadata_contains_exactly_all_ten_tables() -> None:
    expected_tables = {
        "users",
        "user_profiles",
        "user_addresses",
        "restaurants",
        "dishes",
        "carts",
        "cart_items",
        "order_confirmations",
        "orders",
        "order_items",
    }
    assert set(Base.metadata.tables.keys()) == expected_tables


def test_full_relationship_graph(db_session: Session) -> None:
    user = _make_user(db_session)
    profile = UserProfile(
        user_id=user.id,
        diet=DietType.VEG.value,
        allergens=["peanut"],
        city="Bengaluru",
        default_budget=Decimal("500.00"),
    )
    db_session.add(profile)
    address = _make_address(db_session, user)
    restaurant = _make_restaurant(db_session)
    dish = _make_dish(db_session, restaurant)
    cart = Cart(user_id=user.id, restaurant_id=restaurant.id, version=1)
    db_session.add(cart)
    db_session.flush()

    cart_item = CartItem(cart_id=cart.id, dish_id=dish.id, quantity=2)
    db_session.add(cart_item)
    confirmation = _make_confirmation(db_session, user=user, cart=cart, address=address)
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        address_id=address.id,
        delivery_address_snapshot={
            "label": address.label,
            "address_line": address.address_line,
            "city": address.city,
            "postal_code": address.postal_code,
            "lat": address.lat,
            "lng": address.lng,
        },
        confirmation_id=confirmation.id,
        status=OrderStatus.PLACED.value,
        subtotal=Decimal("500.00"),
        delivery_fee=Decimal("30.00"),
        tax=Decimal("25.00"),
        total_amount=Decimal("555.00"),
        eta_minutes=28,
    )
    db_session.add(order)
    db_session.flush()

    order_item = OrderItem(
        order_id=order.id,
        dish_id=dish.id,
        dish_name_snapshot=dish.name,
        unit_price=dish.price,
        quantity=2,
        line_total=Decimal("500.00"),
    )
    db_session.add(order_item)
    db_session.commit()

    assert user.profile is not None and user.profile.diet == "veg"
    assert len(user.addresses) == 1
    assert user.cart is not None and len(user.cart.items) == 1
    assert confirmation.order is not None and confirmation.order.id == order.id
    assert len(order.items) == 1
    assert order.items[0].dish_id == "D0001"


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_all_four_diet_values_accepted(db_session: Session, diet: str) -> None:
    user = _make_user(db_session, email=f"{diet}@example.com")
    profile = UserProfile(user_id=user.id, diet=diet, allergens=[], city="Mumbai")
    db_session.add(profile)
    db_session.commit()
    assert profile.diet == diet


def test_invalid_diet_value_rejected(db_session: Session) -> None:
    user = _make_user(db_session, email="bad-diet@example.com")
    db_session.add(UserProfile(user_id=user.id, diet="keto", allergens=[], city="Mumbai"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


@pytest.mark.parametrize(
    "status",
    ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"],
)
def test_all_six_order_statuses_accepted(db_session: Session, status: str) -> None:
    user = _make_user(db_session, email=f"{status.lower()}@example.com")
    address = _make_address(db_session, user)
    restaurant = _make_restaurant(db_session, restaurant_id=f"R{abs(hash(status)) % 900 + 100}")
    cart = Cart(user_id=user.id, restaurant_id=restaurant.id, version=1)
    db_session.add(cart)
    db_session.flush()
    confirmation = _make_confirmation(db_session, user=user, cart=cart, address=address)
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        address_id=address.id,
        delivery_address_snapshot={"lat": 12.97, "lng": 77.59},
        confirmation_id=confirmation.id,
        status=status,
        subtotal=Decimal("100.00"),
        delivery_fee=Decimal("20.00"),
        tax=Decimal("5.00"),
        total_amount=Decimal("125.00"),
        eta_minutes=20,
    )
    db_session.add(order)
    db_session.commit()
    assert order.status == status


def test_invalid_order_status_rejected(db_session: Session) -> None:
    user = _make_user(db_session, email="bad-status@example.com")
    address = _make_address(db_session, user)
    restaurant = _make_restaurant(db_session)
    cart = Cart(user_id=user.id, restaurant_id=restaurant.id, version=1)
    db_session.add(cart)
    db_session.flush()
    confirmation = _make_confirmation(db_session, user=user, cart=cart, address=address)
    db_session.add(
        Order(
            user_id=user.id,
            restaurant_id=restaurant.id,
            address_id=address.id,
            delivery_address_snapshot={"lat": 12.97, "lng": 77.59},
            confirmation_id=confirmation.id,
            status="PENDING",
            subtotal=Decimal("100.00"),
            delivery_fee=Decimal("20.00"),
            tax=Decimal("5.00"),
            total_amount=Decimal("125.00"),
            eta_minutes=20,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_order_lifecycle_transitions_and_cancellation_policy() -> None:
    assert ORDER_PROGRESS_TRANSITIONS[OrderStatus.PLACED] == frozenset({OrderStatus.ACCEPTED})
    assert ORDER_PROGRESS_TRANSITIONS[OrderStatus.ACCEPTED] == frozenset({OrderStatus.PREPARING})
    assert ORDER_PROGRESS_TRANSITIONS[OrderStatus.PREPARING] == frozenset(
        {OrderStatus.OUT_FOR_DELIVERY}
    )
    assert ORDER_PROGRESS_TRANSITIONS[OrderStatus.OUT_FOR_DELIVERY] == frozenset(
        {OrderStatus.DELIVERED}
    )
    assert ORDER_PROGRESS_TRANSITIONS[OrderStatus.DELIVERED] == frozenset()
    assert ORDER_PROGRESS_TRANSITIONS[OrderStatus.CANCELLED] == frozenset()

    assert CANCELLABLE_ORDER_STATUSES == frozenset({OrderStatus.PLACED, OrderStatus.ACCEPTED})
    for non_cancellable in (
        OrderStatus.PREPARING,
        OrderStatus.OUT_FOR_DELIVERY,
        OrderStatus.DELIVERED,
        OrderStatus.CANCELLED,
    ):
        assert non_cancellable not in CANCELLABLE_ORDER_STATUSES


def test_duplicate_dish_names_in_same_restaurant_allowed(db_session: Session) -> None:
    restaurant = _make_restaurant(db_session, restaurant_id="R001")
    dish_a = _make_dish(db_session, restaurant, dish_id="D0001", name="Rava Upma")
    dish_b = _make_dish(db_session, restaurant, dish_id="D0002", name="Rava Upma")
    db_session.commit()

    assert dish_a.id != dish_b.id
    assert dish_a.name == dish_b.name


@pytest.mark.parametrize("spice_level", [0, 1, 2, 3, 4, 5])
def test_spice_levels_zero_to_five_allowed(db_session: Session, spice_level: int) -> None:
    restaurant = _make_restaurant(db_session, restaurant_id="R001")
    dish = _make_dish(
        db_session,
        restaurant,
        dish_id=f"D000{spice_level + 1}",
        spice_level=spice_level,
    )
    db_session.commit()
    assert dish.spice_level == spice_level


@pytest.mark.parametrize("bad_spice", [-1, 6])
def test_spice_level_out_of_range_rejected(db_session: Session, bad_spice: int) -> None:
    restaurant = _make_restaurant(db_session, restaurant_id="R001")
    with pytest.raises(IntegrityError):
        _make_dish(db_session, restaurant, dish_id="D9001", spice_level=bad_spice)
    db_session.rollback()


@pytest.mark.parametrize("price_band", [1, 2, 3, 4])
def test_price_band_one_to_four_allowed(db_session: Session, price_band: int) -> None:
    restaurant = _make_restaurant(db_session, restaurant_id=f"R00{price_band}", price_band=price_band)
    db_session.commit()
    assert restaurant.price_band == price_band


@pytest.mark.parametrize("bad_band", [0, 5])
def test_price_band_out_of_range_rejected(db_session: Session, bad_band: int) -> None:
    with pytest.raises(IntegrityError):
        _make_restaurant(db_session, restaurant_id="R999", price_band=bad_band)
    db_session.rollback()


def test_foreign_key_enforcement_rejects_orphan_dish(db_session: Session) -> None:
    orphan = Dish(
        id="D9999",
        restaurant_id="R999",
        name="Ghost Dish",
        veg_type="veg",
        jain_friendly=False,
        spice_level=1,
        allergens=[],
        price=Decimal("100.00"),
        prep_minutes=10,
        rating=Decimal("4.0"),
    )
    db_session.add(orphan)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_order_confirmation_id_is_required_and_unique(db_session: Session) -> None:
    user = _make_user(db_session)
    address = _make_address(db_session, user)
    restaurant = _make_restaurant(db_session)
    cart = Cart(user_id=user.id, restaurant_id=restaurant.id, version=1)
    db_session.add(cart)
    db_session.flush()
    confirmation = _make_confirmation(db_session, user=user, cart=cart, address=address)

    first = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        address_id=address.id,
        delivery_address_snapshot={"lat": 12.97, "lng": 77.59},
        confirmation_id=confirmation.id,
        status=OrderStatus.PLACED.value,
        subtotal=Decimal("250.00"),
        delivery_fee=Decimal("20.00"),
        tax=Decimal("10.00"),
        total_amount=Decimal("280.00"),
        eta_minutes=25,
    )
    db_session.add(first)
    db_session.commit()

    duplicate = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        address_id=address.id,
        delivery_address_snapshot={"lat": 12.97, "lng": 77.59},
        confirmation_id=confirmation.id,
        status=OrderStatus.PLACED.value,
        subtotal=Decimal("250.00"),
        delivery_fee=Decimal("20.00"),
        tax=Decimal("10.00"),
        total_amount=Decimal("280.00"),
        eta_minutes=25,
    )
    db_session.add(duplicate)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

    missing_confirmation = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        address_id=address.id,
        delivery_address_snapshot={"lat": 12.97, "lng": 77.59},
        confirmation_id=None,  # type: ignore[arg-type]
        status=OrderStatus.PLACED.value,
        subtotal=Decimal("250.00"),
        delivery_fee=Decimal("20.00"),
        tax=Decimal("10.00"),
        total_amount=Decimal("280.00"),
        eta_minutes=25,
    )
    db_session.add(missing_confirmation)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_confirmation_constraints_on_hash_and_high_value_flag(db_session: Session) -> None:
    user = _make_user(db_session)
    address = _make_address(db_session, user)
    restaurant = _make_restaurant(db_session)
    cart = Cart(user_id=user.id, restaurant_id=restaurant.id, version=1)
    db_session.add(cart)
    db_session.flush()

    with pytest.raises(IntegrityError):
        _make_confirmation(db_session, user=user, cart=cart, address=address, snapshot_hash="short")
    db_session.rollback()

    user = _make_user(db_session, email="hv@example.com")
    address = _make_address(db_session, user)
    restaurant = _make_restaurant(db_session, restaurant_id="R002")
    cart = Cart(user_id=user.id, restaurant_id=restaurant.id, version=1)
    db_session.add(cart)
    db_session.flush()
    with pytest.raises(IntegrityError):
        _make_confirmation(
            db_session,
            user=user,
            cart=cart,
            address=address,
            quoted_total=Decimal("2500.00"),
            requires_high_value=False,
            high_value_confirmed_at=datetime.now(UTC),
        )
    db_session.rollback()


def test_single_default_address_per_user_enforced(db_session: Session) -> None:
    user = _make_user(db_session)
    other = _make_user(db_session, email="bob@example.com")
    _make_address(db_session, user, label="Home", is_default=True)
    _make_address(db_session, other, label="Home", is_default=True)
    db_session.commit()

    with pytest.raises(IntegrityError):
        _make_address(db_session, user, label="Office", is_default=True)
    db_session.rollback()
