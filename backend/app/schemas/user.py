"""User profile and delivery address request/response schemas."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.models.enums import DietType
from app.schemas.common import (
    StrictModel,
    normalize_budget,
    validate_allergens_list,
    validate_non_empty_text,
)


class UserProfileResponse(BaseModel):
    """Authenticated user's dietary and preference profile."""

    model_config = ConfigDict(from_attributes=True)

    diet: DietType
    allergens: list[str]
    city: str | None
    default_budget: Decimal | None


class UserMeResponse(BaseModel):
    """Combined safe user identity and profile."""

    id: UUID
    email: EmailStr
    name: str
    is_active: bool
    profile: UserProfileResponse


class ProfileUpdateRequest(StrictModel):
    """Partial update payload for PATCH /api/users/me/profile.

    Omitted fields are preserved. Setting `default_budget` to null clears it.
    """

    diet: DietType | None = None
    allergens: list[str] | None = None
    city: str | None = Field(default=None, min_length=1, max_length=64)
    default_budget: Decimal | None = Field(default=None)

    @field_validator("allergens")
    @classmethod
    def check_allergens(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return validate_allergens_list(value)

    @field_validator("city")
    @classmethod
    def clean_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_non_empty_text(value, "city")

    @field_validator("default_budget")
    @classmethod
    def check_budget(cls, value: Decimal | None) -> Decimal | None:
        return normalize_budget(value)

    @model_validator(mode="after")
    def reject_explicit_nulls_for_required_fields(self) -> "ProfileUpdateRequest":
        for field_name in ("diet", "allergens"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be null.")
        return self


class AddressCreateRequest(StrictModel):
    """Create a new delivery address for the authenticated user."""

    label: str = Field(min_length=1, max_length=64)
    address_line: str = Field(min_length=1, max_length=500)
    city: str = Field(min_length=1, max_length=64)
    postal_code: str | None = Field(default=None, max_length=16)
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    is_default: bool = False

    @field_validator("label", "address_line", "city")
    @classmethod
    def clean_required_text(cls, value: str, info) -> str:
        return validate_non_empty_text(value, info.field_name or "field")


class AddressUpdateRequest(StrictModel):
    """Partial update payload for PATCH /api/users/me/addresses/{address_id}."""

    label: str | None = Field(default=None, min_length=1, max_length=64)
    address_line: str | None = Field(default=None, min_length=1, max_length=500)
    city: str | None = Field(default=None, min_length=1, max_length=64)
    postal_code: str | None = Field(default=None, max_length=16)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)

    @field_validator("label", "address_line", "city")
    @classmethod
    def clean_optional_text(cls, value: str | None, info) -> str | None:
        if value is None:
            return None
        return validate_non_empty_text(value, info.field_name or "field")

    @model_validator(mode="after")
    def reject_explicit_nulls_for_required_fields(self) -> "AddressUpdateRequest":
        for field_name in ("label", "address_line", "city", "lat", "lng"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be null.")
        return self


class AddressResponse(BaseModel):
    """Delivery address representation."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    label: str
    address_line: str
    city: str
    postal_code: str | None
    lat: float
    lng: float
    is_default: bool
    created_at: datetime
    updated_at: datetime
