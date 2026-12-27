"""Authenticated user profile and delivery address routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.exceptions import AddressInUseError, ResourceNotFoundError
from app.db.session import get_db
from app.models import User
from app.schemas.common import ErrorResponse
from app.schemas.user import (
    AddressCreateRequest,
    AddressResponse,
    AddressUpdateRequest,
    ProfileUpdateRequest,
    UserMeResponse,
    UserProfileResponse,
)
from app.services.user_service import (
    create_address,
    delete_address,
    get_user_profile,
    list_addresses,
    set_default_address,
    update_address,
    update_user_profile,
)

router = APIRouter(
    prefix="/api/users",
    tags=["users"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Missing, invalid, or expired Bearer JWT.",
        },
    },
)


@router.get(
    "/me",
    response_model=UserMeResponse,
    summary="Get authenticated user and dietary profile",
)
def read_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserMeResponse:
    try:
        profile = get_user_profile(db, current_user.id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc

    return UserMeResponse(
        id=current_user.id,
        email=current_user.email,
        name=current_user.full_name,
        is_active=current_user.is_active,
        profile=UserProfileResponse(
            diet=profile.diet,  # type: ignore[arg-type]
            allergens=list(profile.allergens),
            city=profile.city,
            default_budget=profile.default_budget,
        ),
    )


@router.patch(
    "/me/profile",
    response_model=UserProfileResponse,
    summary="Partially update authenticated user's dietary profile",
    description=(
        "Supports diets `veg`, `jain`, `eggetarian`, and `nonveg`, allergens from the dataset "
        "vocabulary (`dairy`, `gluten`, `soy`, `peanut`, `tree_nut`, `egg`, `shellfish`), city, "
        "and positive `default_budget`. Omitted fields are preserved."
    ),
    responses={
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Invalid diet, allergen, budget, null required field, or unknown field."
        },
    },
)
def patch_my_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    try:
        profile = update_user_profile(db, current_user.id, payload)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc

    return UserProfileResponse(
        diet=profile.diet,  # type: ignore[arg-type]
        allergens=list(profile.allergens),
        city=profile.city,
        default_budget=profile.default_budget,
    )


@router.post(
    "/me/addresses",
    response_model=AddressResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a delivery address for the authenticated user",
)
def post_address(
    payload: AddressCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AddressResponse:
    address = create_address(db, current_user.id, payload)
    return AddressResponse.model_validate(address)


@router.get(
    "/me/addresses",
    response_model=list[AddressResponse],
    summary="List delivery addresses owned by the authenticated user",
)
def get_addresses(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AddressResponse]:
    addresses = list_addresses(db, current_user.id)
    return [AddressResponse.model_validate(addr) for addr in addresses]


@router.patch(
    "/me/addresses/{address_id}",
    response_model=AddressResponse,
    summary="Update a delivery address owned by the authenticated user",
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Address does not exist or belongs to another user.",
        },
    },
)
def patch_address(
    address_id: UUID,
    payload: AddressUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AddressResponse:
    try:
        address = update_address(db, current_user.id, address_id, payload)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return AddressResponse.model_validate(address)


@router.delete(
    "/me/addresses/{address_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a delivery address owned by the authenticated user",
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Address does not exist or belongs to another user.",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Address is referenced by existing order records.",
        },
    },
)
def remove_address(
    address_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    try:
        delete_address(db, current_user.id, address_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except AddressInUseError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/me/addresses/{address_id}/default",
    response_model=AddressResponse,
    summary="Set an owned delivery address as the single default",
    description=(
        "Transactionally clears the previous default address and promotes the specified address. "
        "Serialized per user via row locking on PostgreSQL."
    ),
    responses={
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Address does not exist or belongs to another user.",
        },
    },
)
def promote_default_address(
    address_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AddressResponse:
    try:
        address = set_default_address(db, current_user.id, address_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    return AddressResponse.model_validate(address)
