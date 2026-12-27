"""Supported allergen vocabulary and shared Pydantic validators."""

from decimal import Decimal
import re

from pydantic import BaseModel, ConfigDict

# Canonical allergen vocabulary derived from the source dataset.
SUPPORTED_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
)

_STRONG_PASSWORD_SPECIAL = re.compile(r"[^A-Za-z0-9]")


def validate_password_strength(password: str) -> str:
    """Enforce baseline password policy without logging the password value."""
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if len(password) > 128:
        raise ValueError("Password must be at most 128 characters long.")
    if not any(ch.isupper() for ch in password):
        raise ValueError("Password must contain at least one uppercase letter.")
    if not any(ch.islower() for ch in password):
        raise ValueError("Password must contain at least one lowercase letter.")
    if not any(ch.isdigit() for ch in password):
        raise ValueError("Password must contain at least one digit.")
    if not _STRONG_PASSWORD_SPECIAL.search(password):
        raise ValueError("Password must contain at least one special character.")
    return password


def validate_allergens_list(allergens: list[str]) -> list[str]:
    """Validate allergen entries against SUPPORTED_ALLERGENS and reject duplicates."""
    seen: set[str] = set()
    normalized: list[str] = []
    for item in allergens:
        value = item.strip().lower()
        if value not in SUPPORTED_ALLERGENS:
            allowed = ", ".join(sorted(SUPPORTED_ALLERGENS))
            raise ValueError(f"Unsupported allergen {item!r}. Allowed values: {allowed}.")
        if value in seen:
            raise ValueError(f"Duplicate allergen {value!r}.")
        seen.add(value)
        normalized.append(value)
    return normalized


class ErrorResponse(BaseModel):
    """Consistent API error payload."""

    detail: str


class StrictModel(BaseModel):
    """Base request model rejecting unknown/caller-injected fields (e.g., user_id)."""

    model_config = ConfigDict(extra="forbid")


def normalize_budget(value: Decimal | None) -> Decimal | None:
    """Normalize optional currency budget to 2 decimal places."""
    if value is None:
        return None
    if value <= Decimal("0"):
        raise ValueError("Budget must be greater than zero.")
    quantized = value.quantize(Decimal("0.01"))
    if quantized != value:
        raise ValueError("Budget must have at most 2 decimal places.")
    return quantized


def validate_non_empty_text(value: str, field_label: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError(f"{field_label} must not be blank.")
    return stripped
