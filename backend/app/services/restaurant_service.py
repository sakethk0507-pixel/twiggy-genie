"""Restaurant discovery service with SQL filtering and real-time open-hours evaluation."""

from datetime import datetime
from decimal import Decimal
import math

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import ResourceNotFoundError
from app.models import Dish, DishVegType, Restaurant
from app.schemas.restaurant import (
    PaginationMeta,
    RestaurantListResponse,
    RestaurantSummaryResponse,
)
from app.services.policy import evaluate_restaurant_availability


def _to_summary(restaurant: Restaurant, now_utc: datetime | None) -> RestaurantSummaryResponse:
    is_currently_open, reason = evaluate_restaurant_availability(restaurant, now_utc=now_utc)
    return RestaurantSummaryResponse(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        # Untrusted external text returned strictly as data.
        description=restaurant.description,
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        is_currently_open=is_currently_open,
        availability_reason=reason,
        price_band=restaurant.price_band,
    )


def list_restaurants(
    session: Session,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    search: str | None = None,
    minimum_rating: Decimal | None = None,
    maximum_price_band: int | None = None,
    is_open: bool | None = None,
    veg_only: bool | None = None,
    page: int = 1,
    page_size: int = 20,
    now_utc: datetime | None = None,
) -> RestaurantListResponse:
    """Filter and paginate restaurants with deterministic ordering.

    When `is_open` is provided, current availability is computed via
    `evaluate_restaurant_availability()` BEFORE counting and pagination so
    results always match `is_currently_open` (including overnight hours).
    """
    filters = []
    if city is not None and city.strip():
        filters.append(func.lower(Restaurant.city) == city.strip().lower())
    if cuisine is not None and cuisine.strip():
        filters.append(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if search is not None and search.strip():
        pattern = f"%{search.strip()}%"
        filters.append(
            or_(
                Restaurant.name.ilike(pattern),
                Restaurant.description.ilike(pattern),
            )
        )
    if minimum_rating is not None:
        filters.append(Restaurant.rating >= minimum_rating)
    if maximum_price_band is not None:
        filters.append(Restaurant.price_band <= maximum_price_band)
    if veg_only is True:
        filters.append(
            exists(
                select(1).where(
                    Dish.restaurant_id == Restaurant.id,
                    Dish.veg_type == DishVegType.VEG.value,
                )
            )
        )

    order_clauses = (Restaurant.rating.desc(), Restaurant.id.asc())

    if is_open is None:
        count_stmt = select(func.count()).select_from(Restaurant)
        if filters:
            count_stmt = count_stmt.where(*filters)
        total_items = int(session.scalar(count_stmt) or 0)
        total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0

        stmt = select(Restaurant).order_by(*order_clauses).offset((page - 1) * page_size).limit(page_size)
        if filters:
            stmt = stmt.where(*filters)

        rows = session.scalars(stmt).all()
        items = [_to_summary(row, now_utc=now_utc) for row in rows]
    else:
        stmt = select(Restaurant).order_by(*order_clauses)
        if filters:
            stmt = stmt.where(*filters)
        candidates = session.scalars(stmt).all()
        filtered = [
            summary
            for row in candidates
            if (summary := _to_summary(row, now_utc=now_utc)).is_currently_open is is_open
        ]
        total_items = len(filtered)
        total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0
        start = (page - 1) * page_size
        items = filtered[start : start + page_size]

    return RestaurantListResponse(
        items=items,
        pagination=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
        ),
    )


def get_restaurant(
    session: Session,
    restaurant_id: str,
    *,
    now_utc: datetime | None = None,
) -> RestaurantSummaryResponse:
    """Fetch a single restaurant by original dataset ID or raise 404."""
    restaurant = session.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise ResourceNotFoundError(f"Restaurant '{restaurant_id}' not found.")
    return _to_summary(restaurant, now_utc=now_utc)
