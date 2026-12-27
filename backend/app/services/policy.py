"""Deterministic commerce policies: operating hours, diet/allergens, pricing, and ETA."""

from datetime import UTC, datetime, time
from decimal import Decimal, ROUND_HALF_UP
import math
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.core.exceptions import PolicyViolationError
from app.models import DietType, Dish, DishVegType, Restaurant, UserProfile

EARTH_RADIUS_KM = 6371.0
TWO_DP = Decimal("0.01")

DIET_ALLOWED_VEG_TYPES: dict[str, frozenset[str]] = {
    DietType.VEG.value: frozenset({DishVegType.VEG.value}),
    DietType.JAIN.value: frozenset({DishVegType.VEG.value}),
    DietType.EGGETARIAN.value: frozenset({DishVegType.VEG.value, DishVegType.EGG.value}),
    DietType.NONVEG.value: frozenset(
        {DishVegType.VEG.value, DishVegType.EGG.value, DishVegType.NONVEG.value}
    ),
}

ETA_DISCLAIMER = (
    "Estimated using max dish prep time and Haversine great-circle distance "
    "(not live road routing)."
)


def as_utc(dt: datetime) -> datetime:
    """Ensure datetimes returned by SQLite (naive) or PostgreSQL (aware) are UTC-aware."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def round_money(amount: Decimal) -> Decimal:
    """Round a Decimal monetary value to 2 decimal places using ROUND_HALF_UP."""
    return amount.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def parse_open_hours(open_hours: str) -> tuple[time, time] | None:
    """Parse an HH:MM-HH:MM opening-hours window, returning None if malformed."""
    parts = open_hours.strip().split("-")
    if len(parts) != 2:
        return None
    try:
        start_h, start_m = (int(x) for x in parts[0].split(":"))
        end_h, end_m = (int(x) for x in parts[1].split(":"))
        return time(start_h, start_m), time(end_h, end_m)
    except ValueError:
        return None


def evaluate_restaurant_availability(
    restaurant: Restaurant,
    now_utc: datetime | None = None,
) -> tuple[bool, str]:
    """Compute whether a restaurant can currently accept orders.

    Checks BOTH the static `is_open` catalog flag and the `open_hours` window
    in `APP_TIMEZONE` (handling overnight spans such as `18:00-02:00`).
    """
    if not restaurant.is_open:
        return False, "Restaurant is currently marked closed."

    parsed = parse_open_hours(restaurant.open_hours)
    if parsed is None:
        return False, "Restaurant operating hours are unavailable."

    open_time, close_time = parsed
    tz = ZoneInfo(get_settings().app_timezone)
    local_now = as_utc(now_utc or datetime.now(UTC)).astimezone(tz).time().replace(tzinfo=None)

    if open_time == close_time:
        return True, "Open"
    if open_time < close_time:
        is_open_now = open_time <= local_now < close_time
    else:
        # Overnight window (e.g. 18:00-02:00).
        is_open_now = local_now >= open_time or local_now < close_time

    if is_open_now:
        return True, "Open"
    return (
        False,
        f"Restaurant is currently outside operating hours ({restaurant.open_hours} {tz.key}).",
    )


def ensure_restaurant_open(restaurant: Restaurant, now_utc: datetime | None = None) -> None:
    """Raise PolicyViolationError if the restaurant cannot currently accept orders."""
    is_available, reason = evaluate_restaurant_availability(restaurant, now_utc=now_utc)
    if not is_available:
        raise PolicyViolationError(f"{restaurant.name} ({restaurant.id}): {reason}")


def validate_dish_compatibility(dish: Dish, profile: UserProfile) -> None:
    """Enforce stored dietary and allergen restrictions for a single dish."""
    allowed_veg_types = DIET_ALLOWED_VEG_TYPES.get(profile.diet, frozenset())
    if dish.veg_type not in allowed_veg_types:
        raise PolicyViolationError(
            f"Dish '{dish.name}' ({dish.id}) is incompatible with your '{profile.diet}' dietary profile."
        )

    if profile.diet == DietType.JAIN.value and not dish.jain_friendly:
        raise PolicyViolationError(
            f"Dish '{dish.name}' ({dish.id}) is not Jain-friendly."
        )

    blocked_allergens = {a.strip().lower() for a in profile.allergens}
    dish_allergens = {a.strip().lower() for a in dish.allergens}
    overlap = sorted(blocked_allergens & dish_allergens)
    if overlap:
        raise PolicyViolationError(
            f"Dish '{dish.name}' ({dish.id}) contains restricted allergen(s): {', '.join(overlap)}."
        )


def calculate_totals(subtotal: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """Compute (delivery_fee, tax, total_amount) using Decimal arithmetic only."""
    settings = get_settings()
    safe_subtotal = round_money(subtotal)
    delivery_fee = round_money(settings.delivery_fee)
    tax = round_money(safe_subtotal * settings.tax_rate)
    total = round_money(safe_subtotal + delivery_fee + tax)
    return delivery_fee, tax, total


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    for lat, lng in ((lat1, lng1), (lat2, lng2)):
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            raise PolicyViolationError("Invalid delivery or restaurant coordinates.")

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_KM * c


def estimate_eta_minutes(
    *,
    max_prep_minutes: int,
    restaurant_lat: float,
    restaurant_lng: float,
    address_lat: float,
    address_lng: float,
) -> tuple[int, float]:
    """Return (rounded_up_eta_minutes, distance_km) using Haversine travel estimate."""
    speed_kmh = get_settings().avg_delivery_speed_kmh
    distance_km = haversine_km(restaurant_lat, restaurant_lng, address_lat, address_lng)
    travel_minutes = (distance_km / speed_kmh) * 60.0
    total_minutes = max(1, math.ceil(max_prep_minutes + travel_minutes))
    return total_minutes, round(distance_km, 2)
