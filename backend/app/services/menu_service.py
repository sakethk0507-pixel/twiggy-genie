"""Restaurant menu browsing and filtering service."""

from datetime import datetime
from decimal import Decimal
import json
import math

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.exceptions import PolicyViolationError, ResourceNotFoundError
from app.models import Dish, DishVegType, Restaurant
from app.schemas.common import SUPPORTED_ALLERGENS
from app.schemas.dish import DishResponse, MenuResponse
from app.schemas.restaurant import PaginationMeta
from app.services.policy import evaluate_restaurant_availability


def get_restaurant_menu(
    session: Session,
    restaurant_id: str,
    *,
    veg_type: DishVegType | None = None,
    jain_friendly: bool | None = None,
    minimum_price: Decimal | None = None,
    maximum_price: Decimal | None = None,
    maximum_spice_level: int | None = None,
    allergen_exclusions: list[str] | None = None,
    search: str | None = None,
    page: int = 1,
    page_size: int = 25,
    now_utc: datetime | None = None,
) -> MenuResponse:
    """Return a filtered, paginated menu strictly for the requested restaurant."""
    restaurant = session.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise ResourceNotFoundError(f"Restaurant '{restaurant_id}' not found.")

    if (
        minimum_price is not None
        and maximum_price is not None
        and minimum_price > maximum_price
    ):
        raise PolicyViolationError("minimum_price cannot be greater than maximum_price.")

    filters = [Dish.restaurant_id == restaurant.id]
    if veg_type is not None:
        filters.append(Dish.veg_type == veg_type.value)
    if jain_friendly is not None:
        filters.append(Dish.jain_friendly.is_(jain_friendly))
    if minimum_price is not None:
        filters.append(Dish.price >= minimum_price)
    if maximum_price is not None:
        filters.append(Dish.price <= maximum_price)
    if maximum_spice_level is not None:
        filters.append(Dish.spice_level <= maximum_spice_level)
    if search is not None and search.strip():
        filters.append(Dish.name.ilike(f"%{search.strip()}%"))

    if allergen_exclusions:
        for idx, raw_allergen in enumerate(allergen_exclusions):
            normalized = raw_allergen.strip().lower()
            if normalized not in SUPPORTED_ALLERGENS:
                allowed = ", ".join(sorted(SUPPORTED_ALLERGENS))
                raise PolicyViolationError(
                    f"Unsupported allergen exclusion {raw_allergen!r}. Allowed: {allowed}."
                )
            bind = session.get_bind()
            param_name = f"excl_allergen_{idx}"
            if bind is not None and bind.dialect.name == "postgresql":
                filters.append(
                    text(
                        f"NOT (dishes.allergens @> CAST(:{param_name} AS jsonb))"
                    ).bindparams(**{param_name: json.dumps([normalized])})
                )
            else:
                filters.append(
                    text(
                        "NOT EXISTS (SELECT 1 FROM json_each(dishes.allergens) "
                        f"WHERE lower(json_each.value) = :{param_name})"
                    ).bindparams(**{param_name: normalized})
                )

    total_items = int(
        session.scalar(select(func.count()).select_from(Dish).where(*filters)) or 0
    )
    total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0

    rows = session.scalars(
        select(Dish)
        .where(*filters)
        .order_by(Dish.rating.desc(), Dish.id.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    is_currently_open, _ = evaluate_restaurant_availability(restaurant, now_utc=now_utc)
    return MenuResponse(
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        is_currently_open=is_currently_open,
        items=[DishResponse.model_validate(row) for row in rows],
        pagination=PaginationMeta(
            page=page,
            page_size=page_size,
            total_items=total_items,
            total_pages=total_pages,
        ),
    )
