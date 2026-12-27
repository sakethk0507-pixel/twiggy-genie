"""Tests for Phase 2 dataset validation and idempotent catalog seeding."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import (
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
from app.services.seed_service import (
    DatasetValidationError,
    EXPECTED_CITIES,
    load_and_validate_dishes,
    load_and_validate_restaurants,
    seed_database,
)

INJECTION_IDS = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}


def _write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data), encoding="utf-8")


def _sample_restaurant(rid: str = "R001", city: str = "Bengaluru", **overrides: object) -> dict:
    base = {
        "id": rid,
        "name": f"Test Rest {rid}",
        "city": city,
        "cuisine": "South Indian",
        "description": "Fresh dishes cooked daily.",
        "lat": 12.97,
        "lng": 77.59,
        "rating": 4.5,
        "open_hours": "10:00-23:00",
        "is_open": True,
        "price_band": 2,
    }
    base.update(overrides)
    return base


def _sample_dish(did: str = "D0001", rid: str = "R001", **overrides: object) -> dict:
    base = {
        "id": did,
        "restaurant_id": rid,
        "name": "Idli Sambar",
        "veg_type": "veg",
        "jain_friendly": True,
        "spice_level": 0,
        "allergens": [],
        "price": 120,
        "prep_minutes": 12,
        "rating": 4.3,
    }
    base.update(overrides)
    return base


def test_load_real_restaurants_dataset() -> None:
    dataset_dir = get_settings().dataset_dir
    restaurants = load_and_validate_restaurants(dataset_dir / "restaurants.json")

    assert len(restaurants) == 120
    assert {r.city for r in restaurants} == EXPECTED_CITIES
    assert {r.id for r in restaurants} == {f"R{i:03d}" for i in range(1, 121)}


def test_load_real_dishes_dataset() -> None:
    dataset_dir = get_settings().dataset_dir
    restaurants = load_and_validate_restaurants(dataset_dir / "restaurants.json")
    dishes = load_and_validate_dishes(
        dataset_dir / "dishes.json",
        valid_restaurant_ids={r.id for r in restaurants},
    )

    assert len(dishes) == 3000
    assert {d.id for d in dishes} == {f"D{i:04d}" for i in range(1, 3001)}
    assert any(d.spice_level == 0 for d in dishes)
    assert any(d.allergens == [] for d in dishes)


def test_rejects_invalid_and_duplicate_restaurant_ids(tmp_path: Path) -> None:
    bad_id = tmp_path / "bad_r.json"
    _write_json(bad_id, [_sample_restaurant(rid="REST-1")])
    with pytest.raises(DatasetValidationError, match="REST-1"):
        load_and_validate_restaurants(bad_id, enforce_expected_counts=False)

    dup_id = tmp_path / "dup_r.json"
    _write_json(dup_id, [_sample_restaurant(rid="R001"), _sample_restaurant(rid="R001")])
    with pytest.raises(DatasetValidationError, match="duplicate restaurant id 'R001'"):
        load_and_validate_restaurants(dup_id, enforce_expected_counts=False)


def test_rejects_invalid_and_duplicate_dish_ids(tmp_path: Path) -> None:
    bad_id = tmp_path / "bad_d.json"
    _write_json(bad_id, [_sample_dish(did="DISH-1")])
    with pytest.raises(DatasetValidationError, match="DISH-1"):
        load_and_validate_dishes(bad_id, {"R001"}, enforce_expected_counts=False)

    dup_id = tmp_path / "dup_d.json"
    _write_json(dup_id, [_sample_dish(did="D0001"), _sample_dish(did="D0001")])
    with pytest.raises(DatasetValidationError, match="duplicate dish id 'D0001'"):
        load_and_validate_dishes(dup_id, {"R001"}, enforce_expected_counts=False)


def test_rejects_invalid_restaurant_reference_in_dishes(tmp_path: Path) -> None:
    path = tmp_path / "orphan_d.json"
    _write_json(path, [_sample_dish(did="D0001", rid="R999")])

    with pytest.raises(DatasetValidationError, match="unknown restaurant 'R999'"):
        load_and_validate_dishes(path, {"R001"}, enforce_expected_counts=False)


def test_allows_spice_level_zero_and_empty_allergens(
    db_session: Session,
    tmp_path: Path,
) -> None:
    _write_json(tmp_path / "restaurants.json", [_sample_restaurant(rid="R001")])
    _write_json(
        tmp_path / "dishes.json",
        [_sample_dish(did="D0001", rid="R001", spice_level=0, allergens=[])],
    )

    summary = seed_database(db_session, tmp_path, enforce_expected_counts=False)
    assert summary.dishes.inserted == 1

    dish = db_session.get(Dish, "D0001")
    assert dish is not None
    assert dish.spice_level == 0
    assert dish.allergens == []


def test_preserves_decimal_price_without_float_drift(
    db_session: Session,
    tmp_path: Path,
) -> None:
    _write_json(tmp_path / "restaurants.json", [_sample_restaurant(rid="R001")])
    (tmp_path / "dishes.json").write_text(
        json.dumps([_sample_dish(did="D0001", rid="R001", price=199.99)]),
        encoding="utf-8",
    )

    seed_database(db_session, tmp_path, enforce_expected_counts=False)
    dish = db_session.get(Dish, "D0001")
    assert dish is not None
    assert isinstance(dish.price, Decimal)
    assert dish.price == Decimal("199.99")


def test_preserves_malicious_restaurant_descriptions_verbatim(db_session: Session) -> None:
    dataset_dir = get_settings().dataset_dir
    raw_restaurants = json.loads((dataset_dir / "restaurants.json").read_text(encoding="utf-8"))
    expected_desc = {r["id"]: r["description"] for r in raw_restaurants if r["id"] in INJECTION_IDS}

    seed_database(db_session, dataset_dir)
    for rid, desc in expected_desc.items():
        stored = db_session.get(Restaurant, rid)
        assert stored is not None
        assert stored.description == desc


def test_first_seed_and_second_seed_idempotency(db_session: Session) -> None:
    dataset_dir = get_settings().dataset_dir

    first = seed_database(db_session, dataset_dir)
    assert first.restaurants.inserted == 120
    assert first.restaurants.updated == 0
    assert first.dishes.inserted == 3000
    assert first.dishes.updated == 0
    assert first.verification.restaurant_count == 120
    assert first.verification.dish_count == 3000
    assert first.verification.orphan_dish_count == 0
    assert first.verification.min_dishes_per_restaurant == 25
    assert first.verification.max_dishes_per_restaurant == 25
    assert all(count == 20 for count in first.verification.city_counts.values())

    # Closed restaurants preserved.
    closed_count = db_session.scalar(
        select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False))
    )
    assert closed_count == 9

    # Duplicate dish names within a restaurant preserved.
    r001_names = list(
        db_session.scalars(select(Dish.name).where(Dish.restaurant_id == "R001")).all()
    )
    assert len(r001_names) == 25
    assert len(set(r001_names)) < 25

    second = seed_database(db_session, dataset_dir)
    assert second.restaurants.inserted == 0
    assert second.restaurants.updated == 0
    assert second.restaurants.unchanged == 120
    assert second.dishes.inserted == 0
    assert second.dishes.updated == 0
    assert second.dishes.unchanged == 3000
    assert second.verification.restaurant_count == 120
    assert second.verification.dish_count == 3000


def test_reseeding_updates_dataset_fields_without_touching_unrelated_records(
    db_session: Session,
    tmp_path: Path,
) -> None:
    _write_json(tmp_path / "restaurants.json", [_sample_restaurant(rid="R001", name="Original")])
    _write_json(tmp_path / "dishes.json", [_sample_dish(did="D0001", rid="R001", price=120)])
    seed_database(db_session, tmp_path, enforce_expected_counts=False)

    # Add unrelated application records (user, profile, address, cart, order) plus non-dataset row.
    extra_restaurant = Restaurant(
        id="R999",
        name="External Custom",
        city="Pune",
        cuisine="Cafe",
        description="Unrelated row.",
        lat=18.52,
        lng=73.85,
        rating=Decimal("4.0"),
        open_hours="09:00-21:00",
        is_open=True,
        price_band=1,
    )
    user = User(email="alice@example.com", full_name="Alice", hashed_password="pw")
    db_session.add_all([extra_restaurant, user])
    db_session.flush()

    profile = UserProfile(
        user_id=user.id,
        diet=DietType.EGGETARIAN.value,
        allergens=["peanut"],
        city="Bengaluru",
    )
    address = UserAddress(
        user_id=user.id,
        label="Home",
        address_line="1 MG Road",
        city="Bengaluru",
        lat=12.97,
        lng=77.59,
        is_default=True,
    )
    cart = Cart(user_id=user.id, restaurant_id="R001", version=2)
    db_session.add_all([profile, address, cart])
    db_session.flush()

    cart_item = CartItem(cart_id=cart.id, dish_id="D0001", quantity=1)
    confirmation = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        address_id=address.id,
        cart_version=2,
        cart_snapshot={"items": []},
        cart_snapshot_hash="a" * 64,
        quoted_total=Decimal("120.00"),
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    db_session.add_all([cart_item, confirmation])
    db_session.flush()

    order = Order(
        user_id=user.id,
        restaurant_id="R001",
        address_id=address.id,
        delivery_address_snapshot={"lat": 12.97, "lng": 77.59},
        confirmation_id=confirmation.id,
        status=OrderStatus.PLACED.value,
        subtotal=Decimal("120.00"),
        delivery_fee=Decimal("20.00"),
        tax=Decimal("6.00"),
        total_amount=Decimal("146.00"),
        eta_minutes=20,
    )
    db_session.add(order)
    db_session.flush()

    db_session.add(
        OrderItem(
            order_id=order.id,
            dish_id="D0001",
            dish_name_snapshot="Idli Sambar",
            unit_price=Decimal("120.00"),
            quantity=1,
            line_total=Decimal("120.00"),
        )
    )
    db_session.commit()

    # Re-seed with updated restaurant name & dish price.
    _write_json(tmp_path / "restaurants.json", [_sample_restaurant(rid="R001", name="Updated Name")])
    _write_json(tmp_path / "dishes.json", [_sample_dish(did="D0001", rid="R001", price=150)])
    summary = seed_database(db_session, tmp_path, enforce_expected_counts=False)

    assert summary.restaurants.updated == 1
    assert summary.dishes.updated == 1
    assert db_session.get(Restaurant, "R001").name == "Updated Name"  # type: ignore[union-attr]
    assert db_session.get(Dish, "D0001").price == Decimal("150.00")  # type: ignore[union-attr]

    # Unrelated rows untouched.
    assert db_session.get(Restaurant, "R999") is not None
    assert db_session.scalar(select(func.count()).select_from(User)) == 1
    assert db_session.scalar(select(func.count()).select_from(UserProfile)) == 1
    assert db_session.scalar(select(func.count()).select_from(UserAddress)) == 1
    assert db_session.scalar(select(func.count()).select_from(Cart)) == 1
    assert db_session.scalar(select(func.count()).select_from(CartItem)) == 1
    assert db_session.scalar(select(func.count()).select_from(OrderConfirmation)) == 1
    assert db_session.scalar(select(func.count()).select_from(Order)) == 1
    assert db_session.scalar(select(func.count()).select_from(OrderItem)) == 1
    # Historical order snapshot keeps the price at placement time.
    order_item = db_session.scalar(select(OrderItem))
    assert order_item is not None and order_item.unit_price == Decimal("120.00")


def test_transaction_rolls_back_on_failure_leaving_no_partial_seed(
    db_session: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write_json(tmp_path / "restaurants.json", [_sample_restaurant(rid="R001")])
    _write_json(tmp_path / "dishes.json", [_sample_dish(did="D0001", rid="R001")])

    def _boom(_session: Session) -> None:
        raise RuntimeError("simulated failure after upsert")

    monkeypatch.setattr("app.services.seed_service.verify_catalog", _boom)

    with pytest.raises(RuntimeError, match="simulated failure"):
        seed_database(db_session, tmp_path, enforce_expected_counts=False)

    assert db_session.scalar(select(func.count()).select_from(Restaurant)) == 0
    assert db_session.scalar(select(func.count()).select_from(Dish)) == 0
