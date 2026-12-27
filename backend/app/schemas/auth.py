"""Authentication and evaluation-token request/response schemas."""

from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.models.enums import DietType
from app.schemas.common import (
    StrictModel,
    normalize_budget,
    validate_allergens_list,
    validate_non_empty_text,
    validate_password_strength,
)


class SignupRequest(StrictModel):
    """Email/password signup payload."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=120)
    city: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()

    @field_validator("password")
    @classmethod
    def check_password_policy(cls, value: str) -> str:
        return validate_password_strength(value)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        return validate_non_empty_text(value, "name")

    @field_validator("city")
    @classmethod
    def clean_city(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_non_empty_text(value, "city")


class LoginRequest(StrictModel):
    """Email/password login payload."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class SafeUserResponse(BaseModel):
    """Public user representation (never includes password hashes)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr
    name: str
    is_active: bool


class TokenResponse(BaseModel):
    """JWT access token response."""

    access_token: str
    token_type: str = "bearer"


class SignupResponse(BaseModel):
    """Signup response containing safe user fields and access token."""

    user: SafeUserResponse
    access_token: str
    token_type: str = "bearer"


class EvalProfilePayload(StrictModel):
    """Profile payload accepted by POST /api/eval/token."""

    diet: DietType
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=64)
    budget: Decimal | None = Field(default=None, gt=Decimal("0"))

    @field_validator("allergens")
    @classmethod
    def check_allergens(cls, value: list[str]) -> list[str]:
        return validate_allergens_list(value)

    @field_validator("city")
    @classmethod
    def clean_city(cls, value: str) -> str:
        return validate_non_empty_text(value, "city")

    @field_validator("budget")
    @classmethod
    def check_budget(cls, value: Decimal | None) -> Decimal | None:
        return normalize_budget(value)


class EvalTokenRequest(StrictModel):
    """Request wrapper for POST /api/eval/token."""

    profile: EvalProfilePayload


class EvalTokenResponse(BaseModel):
    """Evaluation JWT token response."""

    token: str
