"""Authenticated user shopping cart routes."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_clock, get_current_user
from app.core.exceptions import ConflictError, PolicyViolationError, ResourceNotFoundError
from app.db.session import get_db
from app.models import User
from app.schemas.cart import (
    CartItemAddRequest,
    CartItemUpdateRequest,
    CartResponse,
    CartRestaurantSelectRequest,
)
from app.schemas.common import ErrorResponse
from app.services.cart_service import (
    add_cart_item,
    clear_cart,
    get_cart,
    remove_cart_item,
    select_cart_restaurant,
    update_cart_item,
)

router = APIRouter(
    prefix="/api/cart",
    tags=["cart"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Missing, invalid, or expired Bearer JWT.",
        },
    },
)


@router.get(
    "",
    response_model=CartResponse,
    summary="View the authenticated user's active cart",
)
def read_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> CartResponse:
    return get_cart(db, current_user.id, now_utc=now_utc)


@router.post(
    "/restaurant",
    response_model=CartResponse,
    summary="Explicitly select the active restaurant for an empty cart",
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse, "description": "Restaurant is closed."},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Restaurant not found."},
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Cart has items from a different restaurant.",
        },
    },
)
def set_cart_restaurant(
    payload: CartRestaurantSelectRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> CartResponse:
    try:
        return select_cart_restaurant(
            db, current_user.id, payload.restaurant_id, now_utc=now_utc
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PolicyViolationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc


@router.post(
    "/items",
    response_model=CartResponse,
    summary="Add a dish to the authenticated user's cart",
    description=(
        "Enforces restaurant availability, stored dietary restrictions (veg/jain/eggetarian/nonveg), "
        "stored allergen exclusions, and single-restaurant cart rules on the backend."
    ),
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "Restaurant closed or dish violates dietary/allergen restrictions.",
        },
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Dish not found."},
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Cart already contains items from another restaurant.",
        },
    },
)
def post_cart_item(
    payload: CartItemAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> CartResponse:
    try:
        return add_cart_item(
            db,
            current_user.id,
            payload.dish_id,
            payload.quantity,
            now_utc=now_utc,
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PolicyViolationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc


@router.patch(
    "/items/{cart_item_id}",
    response_model=CartResponse,
    summary="Update quantity of an owned cart item",
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Cart item not found."},
    },
)
def patch_cart_item(
    cart_item_id: UUID,
    payload: CartItemUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> CartResponse:
    try:
        return update_cart_item(
            db,
            current_user.id,
            cart_item_id,
            payload.quantity,
            now_utc=now_utc,
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PolicyViolationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc


@router.delete(
    "/items/{cart_item_id}",
    response_model=CartResponse,
    summary="Remove an item from the authenticated user's cart",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Cart item not found."},
    },
)
def delete_cart_item(
    cart_item_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> CartResponse:
    try:
        return remove_cart_item(db, current_user.id, cart_item_id, now_utc=now_utc)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc


@router.delete(
    "",
    response_model=CartResponse,
    summary="Clear all items from the authenticated user's cart",
)
def empty_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> CartResponse:
    return clear_cart(db, current_user.id, now_utc=now_utc)
