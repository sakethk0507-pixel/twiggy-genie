"""Dish and menu response schemas."""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.models.enums import DishVegType
from app.schemas.restaurant import PaginationMeta


class DishResponse(BaseModel):
    """Menu dish preserving original dataset ID and allergen array."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    restaurant_id: str
    name: str
    veg_type: DishVegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: Decimal
    prep_minutes: int
    rating: Decimal


class MenuResponse(BaseModel):
    """Paginated restaurant menu."""

    restaurant_id: str
    restaurant_name: str
    is_currently_open: bool
    items: list[DishResponse]
    pagination: PaginationMeta
