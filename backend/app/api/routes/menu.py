"""Restaurant menu routes."""

from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_clock
from app.core.exceptions import PolicyViolationError, ResourceNotFoundError
from app.db.session import get_db
from app.models import DishVegType
from app.schemas.common import ErrorResponse
from app.schemas.dish import MenuResponse
from app.services.menu_service import get_restaurant_menu

router = APIRouter(prefix="/api/restaurants", tags=["menu"])


@router.get(
    "/{restaurant_id}/menu",
    response_model=MenuResponse,
    summary="Get filtered, paginated menu for a restaurant",
    description=(
        "Returns only dishes belonging to the requested restaurant, preserving original dish IDs "
        "and supporting `spice_level` 0..5, empty allergen arrays, and SQL allergen exclusions."
    ),
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "model": ErrorResponse,
            "description": "Invalid price range or unsupported allergen exclusion.",
        },
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse, "description": "Restaurant not found."},
    },
)
def read_menu(
    restaurant_id: str,
    veg_type: DishVegType | None = Query(default=None),
    jain_friendly: bool | None = Query(default=None),
    minimum_price: Decimal | None = Query(default=None, gt=Decimal("0")),
    maximum_price: Decimal | None = Query(default=None, gt=Decimal("0")),
    maximum_spice_level: int | None = Query(default=None, ge=0, le=5),
    allergen_exclusions: list[str] | None = Query(default=None),
    search: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    db: Session = Depends(get_db),
    now_utc: datetime = Depends(get_clock),
) -> MenuResponse:
    try:
        return get_restaurant_menu(
            db,
            restaurant_id,
            veg_type=veg_type,
            jain_friendly=jain_friendly,
            minimum_price=minimum_price,
            maximum_price=maximum_price,
            maximum_spice_level=maximum_spice_level,
            allergen_exclusions=allergen_exclusions,
            search=search,
            page=page,
            page_size=page_size,
            now_utc=now_utc,
        )
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc
    except PolicyViolationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message) from exc
