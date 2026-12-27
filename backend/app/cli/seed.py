"""CLI command to validate and idempotently seed Twiggy catalog datasets."""

import sys

from app.core.config import get_settings
from app.db.session import get_session_factory
from app.services.seed_service import DatasetValidationError, seed_database


def main() -> int:
    """Load DATASET_DIR, validate datasets, seed PostgreSQL, and print summary."""
    settings = get_settings()
    session_factory = get_session_factory()

    with session_factory() as session:
        try:
            summary = seed_database(session, settings.dataset_dir)
        except DatasetValidationError as exc:
            print(f"Seed aborted — dataset validation failed: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"Seed aborted — database error: {type(exc).__name__}", file=sys.stderr)
            return 1

    print("Twiggy catalog seed completed.")
    print(f"  Dataset dir : {summary.dataset_dir}")
    print(
        f"  Restaurants : inserted={summary.restaurants.inserted}, "
        f"updated={summary.restaurants.updated}, unchanged={summary.restaurants.unchanged}, "
        f"total={summary.verification.restaurant_count}"
    )
    print(
        f"  Dishes      : inserted={summary.dishes.inserted}, "
        f"updated={summary.dishes.updated}, unchanged={summary.dishes.unchanged}, "
        f"total={summary.verification.dish_count}"
    )
    print(f"  Cities      : {summary.verification.city_counts}")
    print(
        f"  Dishes/rest : min={summary.verification.min_dishes_per_restaurant}, "
        f"max={summary.verification.max_dishes_per_restaurant}, "
        f"orphans={summary.verification.orphan_dish_count}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
