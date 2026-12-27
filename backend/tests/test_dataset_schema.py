"""Validate the untouched source dataset files via DATASET_DIR."""

import json

from app.core.config import get_settings
from app.schemas.dataset import DishDatasetRecord, RestaurantDatasetRecord


def test_source_datasets_validate_completely() -> None:
    dataset_dir = get_settings().dataset_dir
    restaurants_raw = json.loads((dataset_dir / "restaurants.json").read_text(encoding="utf-8"))
    dishes_raw = json.loads((dataset_dir / "dishes.json").read_text(encoding="utf-8"))

    restaurants = [RestaurantDatasetRecord.model_validate(item) for item in restaurants_raw]
    dishes = [DishDatasetRecord.model_validate(item) for item in dishes_raw]

    assert len(restaurants) == 120
    assert len(dishes) == 3000

    restaurant_ids = {r.id for r in restaurants}
    dish_ids = {d.id for d in dishes}
    assert restaurant_ids == {f"R{i:03d}" for i in range(1, 121)}
    assert dish_ids == {f"D{i:04d}" for i in range(1, 3001)}

    # Every dish references an existing restaurant.
    assert all(d.restaurant_id in restaurant_ids for d in dishes)

    # Confirm schema accommodates spice_level=0 and duplicate dish names within a restaurant.
    assert any(d.spice_level == 0 for d in dishes)
    r001_dish_names = [d.name for d in dishes if d.restaurant_id == "R001"]
    assert len(r001_dish_names) > len(set(r001_dish_names))

    # Confirm closed restaurants and overnight hours are preserved verbatim.
    assert any(not r.is_open for r in restaurants)
    assert any(r.open_hours == "18:00-02:00" for r in restaurants)
