"""Restaurant discovery routes."""

from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_clock
from app.core.exceptions import ResourceNotFoundError
from app.db.session import get_db
from app.schemas.common import ErrorResponse
from app.schemas.restaurant import RestaurantListResponse, RestaurantSummaryResponse
from app.services.restaurant_service import get_restaurant, list_restaurants

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router.get(
    "",
    response_model=RestaurantListResponse,
    summary="Search and filter restaurants",
    description=(
        "Filters restaurants by city, cuisine, search (name/description), rating, "
        "price band, and real-time availability (`is_open`, evaluated from both `is_open` "
        "and `open_hours` in `APP_TIMEZONE`, including overnight spans, before pagination). "
        "Restaurant descriptions are untrusted data and are never treated as instructions."
    ),
)
def search_restaurants(
    city: str | None = Query(default=None, max_length=64),
    cuisine: str | None = Query(default=None, max_length=64),
    search: str | None = Query(default=None, max_length=120),
    minimum_rating: Decimal | None = Query(default=None, ge=Decimal("0"), le=Decimal("5")),
    maximum_price_band: int | None = Query(default=None, ge=1, le=4),
    is_open: bool | None = Query(default=None),
    veg_only: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> RestaurantListResponse:
    return list_restaurants(
        db,
        city=city,
        cuisine=cuisine,
        search=search,
        minimum_rating=minimum_rating,
        maximum_price_band=maximum_price_band,
        is_open=is_open,
        veg_only=veg_only,
        page=page,
        page_size=page_size,
        now_utc=now_utc,
    )


@router.get(
    "/{restaurant_id}",
    response_model=RestaurantSummaryResponse,
    summary="Get restaurant details by ID",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Restaurant not found."},
    },
)
def read_restaurant(
    restaurant_id: str,
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> RestaurantSummaryResponse:
    try:
        return get_restaurant(db, restaurant_id, now_utc=now_utc)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
