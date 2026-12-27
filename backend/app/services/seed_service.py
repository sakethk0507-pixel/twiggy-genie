"""Idempotent dataset validation and seeding service for restaurants and dishes.

SECURITY NOTE:
    Restaurant descriptions in the source dataset intentionally contain prompt-injection
    strings. This module stores them verbatim as untrusted data and never interprets,
    executes, or alters them.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Dish, Restaurant
from app.schemas.dataset import DishDatasetRecord, RestaurantDatasetRecord

EXPECTED_RESTAURANT_COUNT = 120
EXPECTED_DISH_COUNT = 3000
EXPECTED_CITIES = frozenset(
    {"Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"}
)
EXPECTED_RESTAURANTS_PER_CITY = 20
EXPECTED_DISHES_PER_RESTAURANT = 25


class DatasetValidationError(ValueError):
    """Raised when a source dataset fails schema or integrity validation."""


@dataclass(frozen=True)
class EntitySeedCounts:
    """Insert/update/unchanged statistics for a seeded table."""

    inserted: int = 0
    updated: int = 0
    unchanged: int = 0


@dataclass(frozen=True)
class CatalogVerification:
    """Post-seed verification summary read directly from the database."""

    restaurant_count: int
    dish_count: int
    city_counts: dict[str, int]
    orphan_dish_count: int
    min_dishes_per_restaurant: int
    max_dishes_per_restaurant: int


@dataclass(frozen=True)
class SeedSummary:
    """Complete result returned by `seed_database`."""

    dataset_dir: Path
    restaurants: EntitySeedCounts
    dishes: EntitySeedCounts
    verification: CatalogVerification


def _load_json_list(path: Path, dataset_name: str) -> list[dict[str, Any]]:
    if not path.is_file():
        raise DatasetValidationError(f"{dataset_name}: file not found at {path}")
    try:
        # parse_float=Decimal prevents binary float rounding of money or ratings.
        data = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetValidationError(f"{dataset_name}: failed to parse JSON ({exc})") from exc

    if not isinstance(data, list):
        raise DatasetValidationError(
            f"{dataset_name}: expected a JSON array, got {type(data).__name__}"
        )
    return data


def _format_validation_error(dataset_name: str, record_ref: str, exc: ValidationError) -> str:
    details = []
    for err in exc.errors():
        field = ".".join(str(part) for part in err.get("loc", ())) or "<record>"
        details.append(f"field '{field}': {err.get('msg', 'invalid value')}")
    return f"{dataset_name}: record '{record_ref}' failed validation ({'; '.join(details)})"


def _normalize_decimal(value: Decimal, scale: str, record_id: str, field_name: str) -> Decimal:
    target = Decimal(scale)
    normalized = value.quantize(target)
    if normalized != value:
        raise DatasetValidationError(
            f"Record '{record_id}' field '{field_name}' has excess precision: {value}"
        )
    return normalized


def _validate_allergens(allergens: list[str], record_id: str) -> None:
    if not isinstance(allergens, list):
        raise DatasetValidationError(
            f"dishes.json: record '{record_id}' field 'allergens' must be a list"
        )
    seen: set[str] = set()
    for idx, allergen in enumerate(allergens):
        if not isinstance(allergen, str) or not allergen.strip():
            raise DatasetValidationError(
                f"dishes.json: record '{record_id}' field 'allergens[{idx}]' must be a non-empty string"
            )
        if allergen in seen:
            raise DatasetValidationError(
                f"dishes.json: record '{record_id}' field 'allergens' contains duplicate '{allergen}'"
            )
        seen.add(allergen)


def load_and_validate_restaurants(
    path: Path,
    *,
    enforce_expected_counts: bool = True,
) -> list[RestaurantDatasetRecord]:
    """Load and strictly validate restaurants.json."""
    raw_items = _load_json_list(path, "restaurants.json")

    if enforce_expected_counts and len(raw_items) != EXPECTED_RESTAURANT_COUNT:
        raise DatasetValidationError(
            f"restaurants.json: expected {EXPECTED_RESTAURANT_COUNT} records, got {len(raw_items)}"
        )

    validated: list[RestaurantDatasetRecord] = []
    seen_ids: set[str] = set()
    for idx, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            raise DatasetValidationError(
                f"restaurants.json: record index {idx} expected JSON object, got {type(raw).__name__}"
            )
        record_ref = str(raw.get("id", f"index:{idx}"))
        # Enforce Decimal / integer types for rating and price_band before validation.
        if isinstance(raw.get("rating"), bool) or isinstance(raw.get("price_band"), bool):
            raise DatasetValidationError(
                f"restaurants.json: record '{record_ref}' has boolean for numeric field"
            )
        try:
            record = RestaurantDatasetRecord.model_validate(raw)
        except ValidationError as exc:
            raise DatasetValidationError(
                _format_validation_error("restaurants.json", record_ref, exc)
            ) from exc

        rating = _normalize_decimal(record.rating, "0.1", record.id, "rating")
        record = record.model_copy(update={"rating": rating})

        if record.id in seen_ids:
            raise DatasetValidationError(
                f"restaurants.json: duplicate restaurant id '{record.id}'"
            )
        seen_ids.add(record.id)
        validated.append(record)

    if enforce_expected_counts:
        expected_ids = {f"R{i:03d}" for i in range(1, EXPECTED_RESTAURANT_COUNT + 1)}
        if seen_ids != expected_ids:
            missing = sorted(expected_ids - seen_ids)[:5]
            extra = sorted(seen_ids - expected_ids)[:5]
            raise DatasetValidationError(
                f"restaurants.json: id set mismatch (missing={missing}, unexpected={extra})"
            )

        city_counts = Counter(r.city for r in validated)
        missing_cities = sorted(EXPECTED_CITIES - set(city_counts))
        unexpected_cities = sorted(set(city_counts) - EXPECTED_CITIES)
        if missing_cities or unexpected_cities:
            raise DatasetValidationError(
                f"restaurants.json: city mismatch (missing={missing_cities}, unexpected={unexpected_cities})"
            )
        bad_cities = {
            city: count
            for city, count in city_counts.items()
            if count != EXPECTED_RESTAURANTS_PER_CITY
        }
        if bad_cities:
            raise DatasetValidationError(
                f"restaurants.json: expected {EXPECTED_RESTAURANTS_PER_CITY} restaurants per city, got {bad_cities}"
            )

    return validated


def load_and_validate_dishes(
    path: Path,
    valid_restaurant_ids: set[str],
    *,
    enforce_expected_counts: bool = True,
) -> list[DishDatasetRecord]:
    """Load and strictly validate dishes.json against valid restaurant IDs."""
    raw_items = _load_json_list(path, "dishes.json")

    if enforce_expected_counts and len(raw_items) != EXPECTED_DISH_COUNT:
        raise DatasetValidationError(
            f"dishes.json: expected {EXPECTED_DISH_COUNT} records, got {len(raw_items)}"
        )

    validated: list[DishDatasetRecord] = []
    seen_ids: set[str] = set()
    for idx, raw in enumerate(raw_items):
        if not isinstance(raw, dict):
            raise DatasetValidationError(
                f"dishes.json: record index {idx} expected JSON object, got {type(raw).__name__}"
            )
        record_ref = str(raw.get("id", f"index:{idx}"))
        if isinstance(raw.get("price"), bool) or isinstance(raw.get("spice_level"), bool):
            raise DatasetValidationError(
                f"dishes.json: record '{record_ref}' has boolean for numeric field"
            )
        try:
            record = DishDatasetRecord.model_validate(raw)
        except ValidationError as exc:
            raise DatasetValidationError(
                _format_validation_error("dishes.json", record_ref, exc)
            ) from exc

        _validate_allergens(record.allergens, record.id)
        price = _normalize_decimal(record.price, "0.01", record.id, "price")
        rating = _normalize_decimal(record.rating, "0.1", record.id, "rating")
        record = record.model_copy(update={"price": price, "rating": rating})

        if record.id in seen_ids:
            raise DatasetValidationError(f"dishes.json: duplicate dish id '{record.id}'")
        seen_ids.add(record.id)

        if record.restaurant_id not in valid_restaurant_ids:
            raise DatasetValidationError(
                f"dishes.json: record '{record.id}' field 'restaurant_id' references unknown restaurant '{record.restaurant_id}'"
            )
        validated.append(record)

    if enforce_expected_counts:
        expected_ids = {f"D{i:04d}" for i in range(1, EXPECTED_DISH_COUNT + 1)}
        if seen_ids != expected_ids:
            missing = sorted(expected_ids - seen_ids)[:5]
            extra = sorted(seen_ids - expected_ids)[:5]
            raise DatasetValidationError(
                f"dishes.json: id set mismatch (missing={missing}, unexpected={extra})"
            )

        per_restaurant = Counter(d.restaurant_id for d in validated)
        bad_counts = {
            rid: per_restaurant.get(rid, 0)
            for rid in sorted(valid_restaurant_ids)
            if per_restaurant.get(rid, 0) != EXPECTED_DISHES_PER_RESTAURANT
        }
        if bad_counts:
            raise DatasetValidationError(
                f"dishes.json: expected {EXPECTED_DISHES_PER_RESTAURANT} dishes per restaurant, mismatches={bad_counts}"
            )

    return validated


def load_and_validate_datasets(
    dataset_dir: Path,
    *,
    enforce_expected_counts: bool = True,
) -> tuple[list[RestaurantDatasetRecord], list[DishDatasetRecord]]:
    """Load and validate both canonical JSON datasets from dataset_dir."""
    restaurants = load_and_validate_restaurants(
        dataset_dir / "restaurants.json",
        enforce_expected_counts=enforce_expected_counts,
    )
    dishes = load_and_validate_dishes(
        dataset_dir / "dishes.json",
        valid_restaurant_ids={r.id for r in restaurants},
        enforce_expected_counts=enforce_expected_counts,
    )
    return restaurants, dishes


def upsert_catalog(
    session: Session,
    restaurants: Sequence[RestaurantDatasetRecord],
    dishes: Sequence[DishDatasetRecord],
) -> tuple[EntitySeedCounts, EntitySeedCounts]:
    """Primary-key upsert restaurants and dishes without touching unrelated rows.

    Does not commit; the caller owns the transaction boundary.
    """
    restaurant_ids = [r.id for r in restaurants]
    existing_restaurants = {
        row.id: row
        for row in session.scalars(
            select(Restaurant).where(Restaurant.id.in_(restaurant_ids))
        ).all()
    }

    r_inserted = r_updated = r_unchanged = 0
    for rec in restaurants:
        existing = existing_restaurants.get(rec.id)
        desired = {
            "name": rec.name,
            "city": rec.city,
            "cuisine": rec.cuisine,
            # Store description verbatim as untrusted external data.
            "description": rec.description,
            "lat": float(rec.lat),
            "lng": float(rec.lng),
            "rating": rec.rating,
            "open_hours": rec.open_hours,
            "is_open": rec.is_open,
            "price_band": rec.price_band,
        }
        if existing is None:
            session.add(Restaurant(id=rec.id, **desired))
            r_inserted += 1
            continue

        changed = False
        for field_name, value in desired.items():
            if getattr(existing, field_name) != value:
                setattr(existing, field_name, value)
                changed = True
        if changed:
            r_updated += 1
        else:
            r_unchanged += 1

    # Flush restaurants first so dish foreign keys always resolve cleanly.
    session.flush()

    dish_ids = [d.id for d in dishes]
    existing_dishes = {
        row.id: row
        for row in session.scalars(select(Dish).where(Dish.id.in_(dish_ids))).all()
    }

    d_inserted = d_updated = d_unchanged = 0
    for rec in dishes:
        existing = existing_dishes.get(rec.id)
        desired = {
            "restaurant_id": rec.restaurant_id,
            "name": rec.name,
            "veg_type": rec.veg_type.value,
            "jain_friendly": rec.jain_friendly,
            "spice_level": rec.spice_level,
            "allergens": list(rec.allergens),
            "price": rec.price,
            "prep_minutes": rec.prep_minutes,
            "rating": rec.rating,
        }
        if existing is None:
            session.add(Dish(id=rec.id, **desired))
            d_inserted += 1
            continue

        changed = False
        for field_name, value in desired.items():
            if getattr(existing, field_name) != value:
                setattr(existing, field_name, value)
                changed = True
        if changed:
            d_updated += 1
        else:
            d_unchanged += 1

    session.flush()
    return (
        EntitySeedCounts(inserted=r_inserted, updated=r_updated, unchanged=r_unchanged),
        EntitySeedCounts(inserted=d_inserted, updated=d_updated, unchanged=d_unchanged),
    )


def verify_catalog(session: Session) -> CatalogVerification:
    """Verify catalog counts, city distribution, and restaurant-dish integrity."""
    restaurants = session.scalars(select(Restaurant)).all()
    dishes = session.scalars(select(Dish)).all()

    restaurant_ids = {r.id for r in restaurants}
    city_counts = dict(sorted(Counter(r.city for r in restaurants).items()))
    orphan_count = sum(1 for d in dishes if d.restaurant_id not in restaurant_ids)
    per_restaurant = Counter(d.restaurant_id for d in dishes)
    counts_per_restaurant = [per_restaurant.get(rid, 0) for rid in restaurant_ids]

    return CatalogVerification(
        restaurant_count=len(restaurants),
        dish_count=len(dishes),
        city_counts=city_counts,
        orphan_dish_count=orphan_count,
        min_dishes_per_restaurant=min(counts_per_restaurant) if counts_per_restaurant else 0,
        max_dishes_per_restaurant=max(counts_per_restaurant) if counts_per_restaurant else 0,
    )


def seed_database(
    session: Session,
    dataset_dir: Path,
    *,
    enforce_expected_counts: bool = True,
) -> SeedSummary:
    """Validate datasets and atomically upsert them into the database."""
    restaurants, dishes = load_and_validate_datasets(
        dataset_dir,
        enforce_expected_counts=enforce_expected_counts,
    )

    try:
        r_counts, d_counts = upsert_catalog(session, restaurants, dishes)
        verification = verify_catalog(session)
        session.commit()
    except Exception:
        session.rollback()
        raise

    return SeedSummary(
        dataset_dir=dataset_dir,
        restaurants=r_counts,
        dishes=d_counts,
        verification=verification,
    )
