"""Domain enums and explicit order lifecycle rules."""

from enum import StrEnum


class DietType(StrEnum):
    """Supported user dietary profiles."""

    VEG = "veg"
    JAIN = "jain"
    EGGETARIAN = "eggetarian"
    NONVEG = "nonveg"


class DishVegType(StrEnum):
    """Veg classification stored on dataset dishes."""

    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class OrderStatus(StrEnum):
    """Order lifecycle states."""

    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


# Strictly linear forward progression; DELIVERED and CANCELLED are terminal.
ORDER_PROGRESS_TRANSITIONS: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PLACED: frozenset({OrderStatus.ACCEPTED}),
    OrderStatus.ACCEPTED: frozenset({OrderStatus.PREPARING}),
    OrderStatus.PREPARING: frozenset({OrderStatus.OUT_FOR_DELIVERY}),
    OrderStatus.OUT_FOR_DELIVERY: frozenset({OrderStatus.DELIVERED}),
    OrderStatus.DELIVERED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
}

# Cancellation policy is kept separate from normal forward progression.
CANCELLABLE_ORDER_STATUSES: frozenset[OrderStatus] = frozenset(
    {OrderStatus.PLACED, OrderStatus.ACCEPTED}
)
