"""Export all ORM models so Alembic metadata discovers every table."""

from app.models.cart import Cart, CartItem
from app.models.catalog import Dish, Restaurant
from app.models.enums import (
    CANCELLABLE_ORDER_STATUSES,
    ORDER_PROGRESS_TRANSITIONS,
    DietType,
    DishVegType,
    OrderStatus,
)
from app.models.order import Order, OrderConfirmation, OrderItem
from app.models.user import User, UserAddress, UserProfile

__all__ = [
    "CANCELLABLE_ORDER_STATUSES",
    "ORDER_PROGRESS_TRANSITIONS",
    "Cart",
    "CartItem",
    "DietType",
    "Dish",
    "DishVegType",
    "Order",
    "OrderConfirmation",
    "OrderItem",
    "OrderStatus",
    "Restaurant",
    "User",
    "UserAddress",
    "UserProfile",
]
