"""Shopping cart request and response schemas."""

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import DishVegType
from app.schemas.common import StrictModel


class CartRestaurantSelectRequest(StrictModel):
    """Explicitly select the active restaurant for an empty cart."""

    restaurant_id: str = Field(min_length=1, max_length=16)


class CartItemAddRequest(StrictModel):
    """Add a dish (by original dataset ID) to the authenticated user's cart."""

    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)


class CartItemUpdateRequest(StrictModel):
    """Update quantity of an existing cart item."""

    quantity: int = Field(ge=1, le=50)


class CartRestaurantInfo(BaseModel):
    """Minimal restaurant metadata attached to a cart."""

    id: str
    name: str
    city: str
    cuisine: str
    is_open: bool
    is_currently_open: bool
    open_hours: str


class CartItemResponse(BaseModel):
    """Cart line item with server-derived unit price and line total."""

    id: UUID
    dish_id: str
    name: str
    veg_type: DishVegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class CartResponse(BaseModel):
    """Authenticated user's active shopping cart."""

    id: UUID
    version: int
    restaurant: CartRestaurantInfo | None
    items: list[CartItemResponse]
    item_count: int
    subtotal: Decimal
