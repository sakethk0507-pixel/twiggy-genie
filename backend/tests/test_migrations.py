"""Alembic migration verification tests (offline SQLite + live PostgreSQL)."""

import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import SQLAlchemyError

BACKEND_DIR = Path(__file__).resolve().parents[1]
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"

EXPECTED_TABLES = {
    "users",
    "user_profiles",
    "user_addresses",
    "restaurants",
    "dishes",
    "carts",
    "cart_items",
    "order_confirmations",
    "orders",
    "order_items",
}


def _make_alembic_config(database_url: str) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    # Escape '%' because ConfigParser treats '%' as interpolation syntax.
    cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    return cfg


def _postgres_is_available(url: str) -> bool:
    engine = create_engine(url, connect_args={"connect_timeout": 2})
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False
    finally:
        engine.dispose()


def test_alembic_script_directory_discovers_single_head() -> None:
    cfg = _make_alembic_config("sqlite:///:memory:")
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["0002_nullable_profile_city"]


def test_offline_sqlite_migration_upgrade_downgrade_cycle(tmp_path: Path) -> None:
    db_file = tmp_path / "migration_test.sqlite"
    url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(url)

    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        tables_after_up = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert tables_after_up == EXPECTED_TABLES
    finally:
        engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_engine(url)
    try:
        tables_after_down = set(inspect(engine).get_table_names()) - {"alembic_version"}
        assert tables_after_down == set()
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")


def test_downgrade_nullable_city_fails_safely_when_null_exists(tmp_path: Path) -> None:
    db_file = tmp_path / "downgrade_guard.sqlite"
    url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(url)

    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, full_name, hashed_password, is_active, "
                    "created_at, updated_at) VALUES "
                    "('11111111111111111111111111111111', 'nullcity@example.com', 'Null City', "
                    "'hash', 1, '2026-12-22 00:00:00', '2026-12-22 00:00:00')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO user_profiles (id, user_id, diet, allergens, city, "
                    "created_at, updated_at) VALUES "
                    "('22222222222222222222222222222222', '11111111111111111111111111111111', "
                    "'veg', '[]', NULL, '2026-12-22 00:00:00', '2026-12-22 00:00:00')"
                )
            )
    finally:
        engine.dispose()

    with pytest.raises(RuntimeError, match="NULL city values"):
        command.downgrade(cfg, "0001_initial_schema")


@pytest.mark.postgres
def test_live_postgres_migration_upgrade_downgrade_cycle() -> None:
    pg_url = os.environ.get("TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("PostgreSQL unavailable: TEST_POSTGRES_URL is not configured.")
    if not _postgres_is_available(pg_url):
        pytest.skip("PostgreSQL unavailable: could not connect to TEST_POSTGRES_URL.")

    cfg = _make_alembic_config(pg_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0001_initial_schema")
    command.upgrade(cfg, "head")

    # Verify downgrade fails cleanly when a NULL city profile exists on PostgreSQL.
    engine = create_engine(pg_url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, email, full_name, hashed_password, is_active, "
                    "created_at, updated_at) VALUES "
                    "('11111111-1111-1111-1111-111111111111', 'pg-nullcity@example.com', 'Null City', "
                    "'hash', true, NOW(), NOW())"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO user_profiles (id, user_id, diet, allergens, city, "
                    "created_at, updated_at) VALUES "
                    "('22222222-2222-2222-2222-222222222222', '11111111-1111-1111-1111-111111111111', "
                    "'veg', '[]'::jsonb, NULL, NOW(), NOW())"
                )
            )
        with pytest.raises(RuntimeError, match="NULL city values"):
            command.downgrade(cfg, "0001_initial_schema")
    finally:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM user_profiles WHERE id = '22222222-2222-2222-2222-222222222222'")
            )
            conn.execute(
                text("DELETE FROM users WHERE id = '11111111-1111-1111-1111-111111111111'")
            )
        engine.dispose()

    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
