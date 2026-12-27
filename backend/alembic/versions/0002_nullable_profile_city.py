"""Make user_profiles.city nullable so regular signup does not force a default city.

Revision ID: 0002_nullable_profile_city
Revises: 0001_initial_schema
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "0002_nullable_profile_city"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("user_profiles") as batch_op:
            batch_op.alter_column(
                "city",
                existing_type=sa.String(length=64),
                nullable=True,
            )
    else:
        op.alter_column(
            "user_profiles",
            "city",
            existing_type=sa.String(length=64),
            nullable=True,
        )


def downgrade() -> None:
    bind = op.get_bind()
    # Refuse to invent city values or corrupt existing rows on downgrade.
    null_count = bind.execute(
        sa.text("SELECT COUNT(*) FROM user_profiles WHERE city IS NULL")
    ).scalar_one()
    if null_count > 0:
        raise RuntimeError(
            f"Cannot downgrade user_profiles.city to NOT NULL: "
            f"{null_count} profile record(s) have NULL city values."
        )

    if bind.dialect.name == "sqlite":
        with op.batch_alter_table("user_profiles") as batch_op:
            batch_op.alter_column(
                "city",
                existing_type=sa.String(length=64),
                nullable=False,
            )
    else:
        op.alter_column(
            "user_profiles",
            "city",
            existing_type=sa.String(length=64),
            nullable=False,
        )
