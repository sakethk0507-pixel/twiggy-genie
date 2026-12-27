"""Order preview, placement, tracking, and cancellation schemas."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.models.enums import OrderStatus
from app.schemas.common import StrictModel


class OrderPreviewRequest(StrictModel):
    """Request an authoritative order preview and confirmation token."""

    address_id: UUID | None = Field(
        default=None,
        description="Owned delivery address UUID; omits to use the user's default address.",
    )
    confirm_high_value: bool = Field(
        default=False,
        description=(
            "Required as true on the second preview request together with "
            "`high_value_challenge_id` when total is strictly greater than "
            "HIGH_VALUE_RECONFIRM_THRESHOLD (default ₹2,000.00)."
        ),
    )
    high_value_challenge_id: UUID | None = Field(
        default=None,
        description=(
            "Pending non-orderable challenge UUID issued by the first preview request "
            "for orders strictly above ₹2,000.00."
        ),
    )


class OrderPlaceRequest(StrictModel):
    """Place an order using a valid, unexpired, single-use confirmation ID."""

    confirmation_id: UUID


class OrderCancelRequest(StrictModel):
    """Optional cancellation reason for cancellable orders (PLACED or ACCEPTED)."""

    reason: str | None = Field(default=None, max_length=500)


class OrderPreviewItem(BaseModel):
    """Preview line item using authoritative database price."""

    dish_id: str
    dish_name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal


class OrderPreviewRestaurant(BaseModel):
    """Restaurant summary included in order preview."""

    id: str
    name: str
    city: str
    cuisine: str
    open_hours: str
    is_currently_open: bool


class OrderDeliveryAddress(BaseModel):
    """Delivery address snapshot shown in preview."""

    id: UUID
    label: str
    address_line: str
    city: str
    postal_code: str | None
    lat: float
    lng: float


class OrderPreviewResponse(BaseModel):
    """Complete order preview returned by POST /api/orders/preview."""

    confirmation_id: UUID | None
    high_value_challenge_id: UUID | None = None
    cart_version: int
    restaurant: OrderPreviewRestaurant
    items: list[OrderPreviewItem]
    subtotal: Decimal
    delivery_fee: Decimal
    tax: Decimal
    total_amount: Decimal
    delivery_address: OrderDeliveryAddress
    estimated_eta_minutes: int
    estimated_distance_km: float
    eta_note: str
    expires_at: datetime | None
    requires_high_value_confirmation: bool
    high_value_confirmed: bool
    high_value_threshold: Decimal


class OrderItemResponse(BaseModel):
    """Immutable placed-order line item."""

    id: UUID
    dish_id: str
    dish_name_snapshot: str
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class OrderResponse(BaseModel):
    """Placed order detail (never exposes internal confirmation hashes)."""

    id: UUID
    restaurant_id: str
    restaurant_name: str
    status: OrderStatus
    subtotal: Decimal
    delivery_fee: Decimal
    tax: Decimal
    total_amount: Decimal
    eta_minutes: int
    eta_note: str
    delivery_address_snapshot: dict[str, Any]
    items: list[OrderItemResponse]
    cancel_reason: str | None
    placed_at: datetime
    cancelled_at: datetime | None
    updated_at: datetime


class OrderTrackingResponse(BaseModel):
    """Order tracking view with allowed next state and cancellation eligibility."""

    order_id: UUID
    status: OrderStatus
    restaurant_id: str
    restaurant_name: str
    eta_minutes: int
    eta_note: str
    can_cancel: bool
    next_status: OrderStatus | None
    placed_at: datetime
    cancelled_at: datetime | None
    updated_at: datetime
