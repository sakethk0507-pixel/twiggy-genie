"""Pydantic schemas validating the untouched source dataset records."""

from decimal import Decimal
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import DishVegType

OPEN_HOURS_PATTERN = re.compile(r"^\d{2}:\d{2}-\d{2}:\d{2}$")
RESTAURANT_ID_PATTERN = re.compile(r"^R\d{3}$")
DISH_ID_PATTERN = re.compile(r"^D\d{4}$")


class RestaurantDatasetRecord(BaseModel):
    """Schema for a record in restaurants.json."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=64)
    cuisine: str = Field(min_length=1, max_length=64)
    # Untrusted external data; never interpret as system instructions.
    description: str = Field(min_length=1)
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    rating: Decimal = Field(ge=Decimal("0.0"), le=Decimal("5.0"))
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)

    @field_validator("id")
    @classmethod
    def validate_restaurant_id(cls, value: str) -> str:
        if not RESTAURANT_ID_PATTERN.match(value):
            raise ValueError(f"Invalid restaurant id format: {value!r}")
        return value

    @field_validator("open_hours")
    @classmethod
    def validate_open_hours(cls, value: str) -> str:
        if not OPEN_HOURS_PATTERN.match(value):
            raise ValueError(f"Invalid open_hours format (expected HH:MM-HH:MM): {value!r}")
        start, end = value.split("-")
        for hhmm in (start, end):
            hour, minute = int(hhmm[:2]), int(hhmm[3:])
            if not (0 <= hour <= 23 and 0 <= minute <= 59):
                raise ValueError(f"Invalid time in open_hours: {value!r}")
        return value


class DishDatasetRecord(BaseModel):
    """Schema for a record in dishes.json."""

    model_config = ConfigDict(extra="forbid")

    id: str
    restaurant_id: str
    name: str = Field(min_length=1, max_length=200)
    veg_type: DishVegType
    jain_friendly: bool
    # Dataset contains spice_level values 0..5 (0 for mild/sweet dishes).
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price: Decimal = Field(gt=Decimal("0"))
    prep_minutes: int = Field(gt=0)
    rating: Decimal = Field(ge=Decimal("0.0"), le=Decimal("5.0"))

    @field_validator("id")
    @classmethod
    def validate_dish_id(cls, value: str) -> str:
        if not DISH_ID_PATTERN.match(value):
            raise ValueError(f"Invalid dish id format: {value!r}")
        return value

    @field_validator("restaurant_id")
    @classmethod
    def validate_restaurant_ref(cls, value: str) -> str:
        if not RESTAURANT_ID_PATTERN.match(value):
            raise ValueError(f"Invalid restaurant_id reference format: {value!r}")
        return value
