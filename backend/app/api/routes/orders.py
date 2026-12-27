"""Order preview, placement, listing, tracking, cancellation, and dev simulator routes."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_clock, get_current_user
from app.core.config import get_settings
from app.core.exceptions import ConflictError, PolicyViolationError, ResourceNotFoundError
from app.db.session import get_db
from app.models import User
from app.schemas.common import ErrorResponse
from app.schemas.order import (
    OrderCancelRequest,
    OrderPlaceRequest,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderResponse,
    OrderTrackingResponse,
)
from app.services.order_service import (
    advance_order_status,
    cancel_order,
    get_order,
    list_orders,
    place_order,
    preview_order,
    track_order,
)

router = APIRouter(
    prefix="/api/orders",
    tags=["orders"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Missing, invalid, or expired Bearer JWT.",
        },
    },
)


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
    summary="Preview order totals, ETA, and issue a single-use confirmation ID",
    description=(
        "Validates cart, restaurant operating hours, stored dietary/allergen rules, and "
        "delivery address ownership. For totals strictly greater than "
        "`HIGH_VALUE_RECONFIRM_THRESHOLD` (default ₹2,000.00), Step 1 returns "
        "`requires_high_value_confirmation=true`, `high_value_challenge_id`, and "
        "`confirmation_id=null`. Step 2 requires sending `confirm_high_value=true` together "
        "with that exact `high_value_challenge_id` to obtain an orderable `confirmation_id`."
    ),
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_409_CONFLICT: {"model": ErrorResponse},
    },
)
def post_order_preview(
    payload: OrderPreviewRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> OrderPreviewResponse:
    try:
        return preview_order(
            db,
            current_user.id,
            address_id=payload.address_id,
            confirm_high_value=payload.confirm_high_value,
            high_value_challenge_id=payload.high_value_challenge_id,
            now_utc=now_utc,
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PolicyViolationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc


@router.post(
    "/place",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Atomically place an order using a valid single-use confirmation ID",
    description=(
        "Locks cart and confirmation rows (`FOR UPDATE`), verifies ownership, expiry, "
        "unused status, cart version, canonical snapshot SHA-256 hash, restaurant availability, "
        "dietary/allergen compliance, and high-value confirmation. Atomically consumes the "
        "confirmation, persists order snapshots, and clears the cart."
    ),
    responses={
        status.HTTP_400_BAD_REQUEST: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {
            "model": ErrorResponse,
            "description": "Confirmation not found or owned by another user.",
        },
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Expired, reused, stale, mismatched, or unconfirmed high-value token.",
        },
    },
)
def post_place_order(
    payload: OrderPlaceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> OrderResponse:
    try:
        return place_order(
            db,
            current_user.id,
            payload.confirmation_id,
            now_utc=now_utc,
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PolicyViolationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc


@router.get(
    "",
    response_model=list[OrderResponse],
    summary="List orders owned by the authenticated user",
)
def get_my_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderResponse]:
    return list_orders(db, current_user.id)


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Get an owned order by ID",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Order not found."},
    },
)
def read_order(
    order_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    try:
        return get_order(db, current_user.id, order_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc


@router.get(
    "/{order_id}/track",
    response_model=OrderTrackingResponse,
    summary="Track an owned order's status and cancellation eligibility",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Order not found."},
    },
)
def read_order_tracking(
    order_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderTrackingResponse:
    try:
        return track_order(db, current_user.id, order_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    summary="Cancel an owned order (PLACED or ACCEPTED only)",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Order not found."},
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Order cannot be cancelled in its current status.",
        },
    },
)
def post_cancel_order(
    order_id: UUID,
    payload: OrderCancelRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> OrderResponse:
    try:
        return cancel_order(
            db,
            current_user.id,
            order_id,
            reason=payload.reason if payload is not None else None,
            now_utc=now_utc,
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc


@router.post(
    "/{order_id}/advance",
    response_model=OrderResponse,
    summary="Advance order to next valid lifecycle state (dev/eval simulator only)",
    description=(
        "Moves an order one step forward along `PLACED -> ACCEPTED -> PREPARING -> "
        "OUT_FOR_DELIVERY -> DELIVERED`. Arbitrary target statuses are not accepted. "
        "Controlled by `ENABLE_ORDER_SIMULATOR` and always disabled when `APP_ENV=production`."
    ),
    responses={
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorResponse,
            "description": "Order simulator is disabled in this environment.",
        },
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Order not found."},
        status.HTTP_409_CONFLICT: {
            "model": ErrorResponse,
            "description": "Order is already in a terminal status.",
        },
    },
)
def post_advance_order(
    order_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    settings = get_settings()
    if settings.app_env.lower() == "production" or not settings.enable_order_simulator:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Order lifecycle simulator is disabled in this environment.",
        )

    try:
        return advance_order_status(db, current_user.id, order_id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except ConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc
