"""User profile and delivery address management service."""

from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import AddressInUseError, ResourceNotFoundError
from app.models import User, UserAddress, UserProfile
from app.schemas.user import (
    AddressCreateRequest,
    AddressUpdateRequest,
    ProfileUpdateRequest,
)


def _lock_user_row(session: Session, user_id: UUID) -> None:
    """Serialize per-user default-address mutations on row-locking databases (PostgreSQL)."""
    session.execute(select(User.id).where(User.id == user_id).with_for_update()).one()


def get_user_profile(session: Session, user_id: UUID) -> UserProfile:
    """Fetch the authenticated user's profile."""
    profile = session.scalar(select(UserProfile).where(UserProfile.user_id == user_id))
    if profile is None:
        raise ResourceNotFoundError("User profile not found.")
    return profile


def update_user_profile(
    session: Session,
    user_id: UUID,
    payload: ProfileUpdateRequest,
) -> UserProfile:
    """Partially update the authenticated user's profile, preserving omitted fields."""
    profile = get_user_profile(session, user_id)
    fields_set = payload.model_fields_set

    if "diet" in fields_set and payload.diet is not None:
        profile.diet = payload.diet.value
    if "allergens" in fields_set and payload.allergens is not None:
        profile.allergens = list(payload.allergens)
    if "city" in fields_set:
        profile.city = payload.city
    if "default_budget" in fields_set:
        profile.default_budget = payload.default_budget

    session.commit()
    session.refresh(profile)
    return profile


def create_address(
    session: Session,
    user_id: UUID,
    payload: AddressCreateRequest,
) -> UserAddress:
    """Create a delivery address for the authenticated user."""
    try:
        if payload.is_default:
            _lock_user_row(session, user_id)
            session.execute(
                update(UserAddress)
                .where(UserAddress.user_id == user_id, UserAddress.is_default.is_(True))
                .values(is_default=False)
            )
            session.flush()

        address = UserAddress(
            user_id=user_id,
            label=payload.label,
            address_line=payload.address_line,
            city=payload.city,
            postal_code=payload.postal_code,
            lat=payload.lat,
            lng=payload.lng,
            is_default=payload.is_default,
        )
        session.add(address)
        session.commit()
        session.refresh(address)
        return address
    except Exception:
        session.rollback()
        raise


def list_addresses(session: Session, user_id: UUID) -> list[UserAddress]:
    """List delivery addresses owned strictly by the authenticated user."""
    return list(
        session.scalars(
            select(UserAddress)
            .where(UserAddress.user_id == user_id)
            .order_by(UserAddress.is_default.desc(), UserAddress.created_at.asc())
        ).all()
    )


def _get_owned_address(session: Session, user_id: UUID, address_id: UUID) -> UserAddress:
    address = session.scalar(
        select(UserAddress).where(
            UserAddress.id == address_id,
            UserAddress.user_id == user_id,
        )
    )
    if address is None:
        raise ResourceNotFoundError("Address not found.")
    return address


def update_address(
    session: Session,
    user_id: UUID,
    address_id: UUID,
    payload: AddressUpdateRequest,
) -> UserAddress:
    """Partially update an address owned by the authenticated user."""
    address = _get_owned_address(session, user_id, address_id)
    fields_set = payload.model_fields_set

    for field_name in ("label", "address_line", "city", "postal_code", "lat", "lng"):
        if field_name in fields_set:
            setattr(address, field_name, getattr(payload, field_name))

    session.commit()
    session.refresh(address)
    return address


def delete_address(session: Session, user_id: UUID, address_id: UUID) -> None:
    """Delete an address owned by the authenticated user unless referenced."""
    address = _get_owned_address(session, user_id, address_id)
    try:
        session.delete(address)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise AddressInUseError(
            "Address cannot be deleted because it is referenced by existing order records."
        ) from exc


def set_default_address(session: Session, user_id: UUID, address_id: UUID) -> UserAddress:
    """Atomically switch the user's single default address without violating the partial index."""
    try:
        _lock_user_row(session, user_id)
        address = _get_owned_address(session, user_id, address_id)

        if not address.is_default:
            # Flush clearing old default BEFORE setting new default for PostgreSQL partial unique index.
            session.execute(
                update(UserAddress)
                .where(
                    UserAddress.user_id == user_id,
                    UserAddress.is_default.is_(True),
                    UserAddress.id != address.id,
                )
                .values(is_default=False)
            )
            session.flush()
            address.is_default = True

        session.commit()
        session.refresh(address)
        return address
    except Exception:
        session.rollback()
        raise
