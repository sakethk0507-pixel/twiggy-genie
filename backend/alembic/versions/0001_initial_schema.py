"""Initial database schema for Twiggy Commerce API.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("hashed_password", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)

    op.create_table(
        "restaurants",
        sa.Column("id", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("city", sa.String(length=64), nullable=False),
        sa.Column("cuisine", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("rating", sa.Numeric(precision=2, scale=1), nullable=False),
        sa.Column("open_hours", sa.String(length=32), nullable=False),
        sa.Column("is_open", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("price_band", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("lat >= -90 AND lat <= 90", name=op.f("ck_restaurants_lat_range")),
        sa.CheckConstraint("lng >= -180 AND lng <= 180", name=op.f("ck_restaurants_lng_range")),
        sa.CheckConstraint("rating >= 0 AND rating <= 5", name=op.f("ck_restaurants_rating_range")),
        sa.CheckConstraint(
            "price_band >= 1 AND price_band <= 4",
            name=op.f("ck_restaurants_price_band_range"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_restaurants")),
    )
    op.create_index(op.f("ix_restaurants_name"), "restaurants", ["name"], unique=False)
    op.create_index(op.f("ix_restaurants_city"), "restaurants", ["city"], unique=False)
    op.create_index(op.f("ix_restaurants_cuisine"), "restaurants", ["cuisine"], unique=False)
    op.create_index(op.f("ix_restaurants_is_open"), "restaurants", ["is_open"], unique=False)
    op.create_index(op.f("ix_restaurants_price_band"), "restaurants", ["price_band"], unique=False)

    op.create_table(
        "user_profiles",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("diet", sa.String(length=16), nullable=False),
        sa.Column("allergens", JSON_TYPE, server_default=sa.text("'[]'"), nullable=False),
        sa.Column("city", sa.String(length=64), nullable=False),
        sa.Column("default_budget", sa.Numeric(precision=10, scale=2), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "diet IN ('veg', 'jain', 'eggetarian', 'nonveg')",
            name=op.f("ck_user_profiles_valid_diet"),
        ),
        sa.CheckConstraint(
            "default_budget IS NULL OR default_budget > 0",
            name=op.f("ck_user_profiles_positive_budget"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_profiles_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_profiles")),
        sa.UniqueConstraint("user_id", name=op.f("uq_user_profiles_user_id")),
    )

    op.create_table(
        "user_addresses",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("label", sa.String(length=64), nullable=False),
        sa.Column("address_line", sa.Text(), nullable=False),
        sa.Column("city", sa.String(length=64), nullable=False),
        sa.Column("postal_code", sa.String(length=16), nullable=True),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("lat >= -90 AND lat <= 90", name=op.f("ck_user_addresses_lat_range")),
        sa.CheckConstraint("lng >= -180 AND lng <= 180", name=op.f("ck_user_addresses_lng_range")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_addresses_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_addresses")),
    )
    op.create_index(op.f("ix_user_addresses_user_id"), "user_addresses", ["user_id"], unique=False)
    op.create_index(
        "uq_user_addresses_single_default",
        "user_addresses",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("is_default = true"),
        sqlite_where=sa.text("is_default = 1"),
    )

    op.create_table(
        "dishes",
        sa.Column("id", sa.String(length=16), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("veg_type", sa.String(length=16), nullable=False),
        sa.Column("jain_friendly", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("spice_level", sa.Integer(), nullable=False),
        sa.Column("allergens", JSON_TYPE, server_default=sa.text("'[]'"), nullable=False),
        sa.Column("price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("prep_minutes", sa.Integer(), nullable=False),
        sa.Column("rating", sa.Numeric(precision=2, scale=1), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')",
            name=op.f("ck_dishes_valid_veg_type"),
        ),
        sa.CheckConstraint(
            "spice_level >= 0 AND spice_level <= 5",
            name=op.f("ck_dishes_spice_level_range"),
        ),
        sa.CheckConstraint("price > 0", name=op.f("ck_dishes_positive_price")),
        sa.CheckConstraint("prep_minutes > 0", name=op.f("ck_dishes_positive_prep_minutes")),
        sa.CheckConstraint("rating >= 0 AND rating <= 5", name=op.f("ck_dishes_rating_range")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_dishes_restaurant_id_restaurants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dishes")),
    )
    op.create_index(op.f("ix_dishes_restaurant_id"), "dishes", ["restaurant_id"], unique=False)
    op.create_index(op.f("ix_dishes_name"), "dishes", ["name"], unique=False)
    op.create_index(op.f("ix_dishes_veg_type"), "dishes", ["veg_type"], unique=False)
    op.create_index(op.f("ix_dishes_jain_friendly"), "dishes", ["jain_friendly"], unique=False)
    op.create_index(op.f("ix_dishes_price"), "dishes", ["price"], unique=False)

    op.create_table(
        "carts",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("version >= 1", name=op.f("ck_carts_positive_version")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_carts_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_carts_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_carts")),
        sa.UniqueConstraint("user_id", name=op.f("uq_carts_user_id")),
    )

    op.create_table(
        "cart_items",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("cart_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dish_id", sa.String(length=16), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("quantity >= 1", name=op.f("ck_cart_items_positive_quantity")),
        sa.ForeignKeyConstraint(
            ["cart_id"],
            ["carts.id"],
            name=op.f("fk_cart_items_cart_id_carts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["dish_id"],
            ["dishes.id"],
            name=op.f("fk_cart_items_dish_id_dishes"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cart_items")),
        sa.UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
    )
    op.create_index(op.f("ix_cart_items_cart_id"), "cart_items", ["cart_id"], unique=False)
    op.create_index(op.f("ix_cart_items_dish_id"), "cart_items", ["dish_id"], unique=False)

    op.create_table(
        "order_confirmations",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("cart_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("address_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("cart_version", sa.Integer(), nullable=False),
        sa.Column("cart_snapshot", JSON_TYPE, nullable=False),
        sa.Column("cart_snapshot_hash", sa.String(length=64), nullable=False),
        sa.Column("quoted_total", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column(
            "requires_high_value_reconfirmation",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("high_value_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "cart_version >= 1",
            name=op.f("ck_order_confirmations_positive_cart_version"),
        ),
        sa.CheckConstraint(
            "length(cart_snapshot_hash) = 64",
            name=op.f("ck_order_confirmations_snapshot_hash_len_64"),
        ),
        sa.CheckConstraint(
            "quoted_total >= 0",
            name=op.f("ck_order_confirmations_non_negative_quoted_total"),
        ),
        sa.CheckConstraint(
            "high_value_confirmed_at IS NULL OR requires_high_value_reconfirmation = true",
            name=op.f("ck_order_confirmations_high_value_confirmed_implies_required"),
        ),
        sa.ForeignKeyConstraint(
            ["address_id"],
            ["user_addresses.id"],
            name=op.f("fk_order_confirmations_address_id_user_addresses"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["cart_id"],
            ["carts.id"],
            name=op.f("fk_order_confirmations_cart_id_carts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_order_confirmations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_confirmations")),
    )
    op.create_index(
        op.f("ix_order_confirmations_user_id"),
        "order_confirmations",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_order_confirmations_cart_id"),
        "order_confirmations",
        ["cart_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_order_confirmations_expires_at"),
        "order_confirmations",
        ["expires_at"],
        unique=False,
    )

    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("restaurant_id", sa.String(length=16), nullable=False),
        sa.Column("address_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("delivery_address_snapshot", JSON_TYPE, nullable=False),
        sa.Column("confirmation_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default=sa.text("'PLACED'"),
            nullable=False,
        ),
        sa.Column("subtotal", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("delivery_fee", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("tax", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("total_amount", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("eta_minutes", sa.Integer(), nullable=False),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', "
            "'DELIVERED', 'CANCELLED')",
            name=op.f("ck_orders_valid_status"),
        ),
        sa.CheckConstraint("subtotal >= 0", name=op.f("ck_orders_non_negative_subtotal")),
        sa.CheckConstraint("delivery_fee >= 0", name=op.f("ck_orders_non_negative_delivery_fee")),
        sa.CheckConstraint("tax >= 0", name=op.f("ck_orders_non_negative_tax")),
        sa.CheckConstraint("total_amount >= 0", name=op.f("ck_orders_non_negative_total_amount")),
        sa.CheckConstraint("eta_minutes > 0", name=op.f("ck_orders_positive_eta_minutes")),
        sa.ForeignKeyConstraint(
            ["address_id"],
            ["user_addresses.id"],
            name=op.f("fk_orders_address_id_user_addresses"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["confirmation_id"],
            ["order_confirmations.id"],
            name=op.f("fk_orders_confirmation_id_order_confirmations"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_orders_restaurant_id_restaurants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_orders_user_id_users"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("confirmation_id", name=op.f("uq_orders_confirmation_id")),
    )
    op.create_index(op.f("ix_orders_user_id"), "orders", ["user_id"], unique=False)
    op.create_index(op.f("ix_orders_restaurant_id"), "orders", ["restaurant_id"], unique=False)
    op.create_index(op.f("ix_orders_status"), "orders", ["status"], unique=False)

    op.create_table(
        "order_items",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("order_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("dish_id", sa.String(length=16), nullable=False),
        sa.Column("dish_name_snapshot", sa.String(length=200), nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("line_total", sa.Numeric(precision=10, scale=2), nullable=False),
        sa.CheckConstraint("unit_price > 0", name=op.f("ck_order_items_positive_unit_price")),
        sa.CheckConstraint("quantity >= 1", name=op.f("ck_order_items_positive_quantity")),
        sa.CheckConstraint(
            "line_total >= 0",
            name=op.f("ck_order_items_non_negative_line_total"),
        ),
        sa.ForeignKeyConstraint(
            ["dish_id"],
            ["dishes.id"],
            name=op.f("fk_order_items_dish_id_dishes"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["orders.id"],
            name=op.f("fk_order_items_order_id_orders"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_items")),
    )
    op.create_index(op.f("ix_order_items_order_id"), "order_items", ["order_id"], unique=False)
    op.create_index(op.f("ix_order_items_dish_id"), "order_items", ["dish_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_order_items_dish_id"), table_name="order_items")
    op.drop_index(op.f("ix_order_items_order_id"), table_name="order_items")
    op.drop_table("order_items")

    op.drop_index(op.f("ix_orders_status"), table_name="orders")
    op.drop_index(op.f("ix_orders_restaurant_id"), table_name="orders")
    op.drop_index(op.f("ix_orders_user_id"), table_name="orders")
    op.drop_table("orders")

    op.drop_index(op.f("ix_order_confirmations_expires_at"), table_name="order_confirmations")
    op.drop_index(op.f("ix_order_confirmations_cart_id"), table_name="order_confirmations")
    op.drop_index(op.f("ix_order_confirmations_user_id"), table_name="order_confirmations")
    op.drop_table("order_confirmations")

    op.drop_index(op.f("ix_cart_items_dish_id"), table_name="cart_items")
    op.drop_index(op.f("ix_cart_items_cart_id"), table_name="cart_items")
    op.drop_table("cart_items")

    op.drop_table("carts")

    op.drop_index(op.f("ix_dishes_price"), table_name="dishes")
    op.drop_index(op.f("ix_dishes_jain_friendly"), table_name="dishes")
    op.drop_index(op.f("ix_dishes_veg_type"), table_name="dishes")
    op.drop_index(op.f("ix_dishes_name"), table_name="dishes")
    op.drop_index(op.f("ix_dishes_restaurant_id"), table_name="dishes")
    op.drop_table("dishes")

    op.drop_index("uq_user_addresses_single_default", table_name="user_addresses")
    op.drop_index(op.f("ix_user_addresses_user_id"), table_name="user_addresses")
    op.drop_table("user_addresses")

    op.drop_table("user_profiles")

    op.drop_index(op.f("ix_restaurants_price_band"), table_name="restaurants")
    op.drop_index(op.f("ix_restaurants_is_open"), table_name="restaurants")
    op.drop_index(op.f("ix_restaurants_cuisine"), table_name="restaurants")
    op.drop_index(op.f("ix_restaurants_city"), table_name="restaurants")
    op.drop_index(op.f("ix_restaurants_name"), table_name="restaurants")
    op.drop_table("restaurants")

    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")
