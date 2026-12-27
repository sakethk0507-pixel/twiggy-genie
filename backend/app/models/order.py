"""Order confirmation, order, and order item models."""

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, JSONType, utc_now
from app.models.enums import OrderStatus

if TYPE_CHECKING:
    from app.models.catalog import Dish, Restaurant
    from app.models.user import User, UserAddress

_ALLOWED_ORDER_STATUSES_SQL = ", ".join(f"'{s.value}'" for s in OrderStatus)


class OrderConfirmation(Base):
    """Single-use, expiring confirmation bound to a user, address, and cart snapshot.

    Concurrency and atomicity are enforced by combining transactional row locks,
    conditional UPDATE on consumed_at IS NULL, and the UNIQUE orders.confirmation_id FK.
    """

    __tablename__ = "order_confirmations"
    __table_args__ = (
        CheckConstraint("cart_version >= 1", name="positive_cart_version"),
        CheckConstraint("length(cart_snapshot_hash) = 64", name="snapshot_hash_len_64"),
        CheckConstraint("quoted_total >= 0", name="non_negative_quoted_total"),
        CheckConstraint(
            "high_value_confirmed_at IS NULL OR requires_high_value_reconfirmation = true",
            name="high_value_confirmed_implies_required",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    cart_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("carts.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    address_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_addresses.id", ondelete="RESTRICT"),
        nullable=False,
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    cart_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    cart_snapshot_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    quoted_total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    requires_high_value_reconfirmation: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    high_value_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), index=True, nullable=False
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="order_confirmations")
    address: Mapped["UserAddress"] = relationship()
    order: Mapped["Order | None"] = relationship(
        back_populates="confirmation",
        uselist=False,
    )


class Order(Base):
    """Placed food order linked 1:1 to its single-use OrderConfirmation."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(f"status IN ({_ALLOWED_ORDER_STATUSES_SQL})", name="valid_status"),
        CheckConstraint("subtotal >= 0", name="non_negative_subtotal"),
        CheckConstraint("delivery_fee >= 0", name="non_negative_delivery_fee"),
        CheckConstraint("tax >= 0", name="non_negative_tax"),
        CheckConstraint("total_amount >= 0", name="non_negative_total_amount"),
        CheckConstraint("eta_minutes > 0", name="positive_eta_minutes"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    address_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_addresses.id", ondelete="SET NULL"),
        nullable=True,
    )
    delivery_address_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    # NOT NULL + UNIQUE enforces exactly one order per confirmation without circular FKs.
    confirmation_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("order_confirmations.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32),
        default=OrderStatus.PLACED.value,
        server_default=text(f"'{OrderStatus.PLACED.value}'"),
        index=True,
        nullable=False,
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    delivery_fee: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    tax: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    eta_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="orders")
    restaurant: Mapped["Restaurant"] = relationship()
    address: Mapped["UserAddress | None"] = relationship()
    confirmation: Mapped["OrderConfirmation"] = relationship(back_populates="order")
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )


class OrderItem(Base):
    """Immutable snapshot of a dish line item within a placed order."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("unit_price > 0", name="positive_unit_price"),
        CheckConstraint("quantity >= 1", name="positive_quantity"),
        CheckConstraint("line_total >= 0", name="non_negative_line_total"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    dish_id: Mapped[str] = mapped_column(
        String(16),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        index=True,
        nullable=False,
    )
    dish_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    order: Mapped["Order"] = relationship(back_populates="items")
    dish: Mapped["Dish"] = relationship()
