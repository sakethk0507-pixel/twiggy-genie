"""Live PostgreSQL tests for Phase 3 default-address locking and partial unique index."""

import os
from pathlib import Path
from uuid import UUID

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, delete, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.db.session import get_db
from app.main import create_app
from app.models import Cart, User, UserAddress, UserProfile

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _pg_ready(url: str) -> bool:
    eng = create_engine(url, connect_args={"connect_timeout": 2})
    try:
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False
    finally:
        eng.dispose()


@pytest.mark.postgres
def test_postgres_auth_profile_and_single_default_address_index() -> None:
    pg_url = os.environ.get("TEST_POSTGRES_URL")
    if not pg_url or not _pg_ready(pg_url):
        pytest.skip("PostgreSQL unavailable: TEST_POSTGRES_URL not configured or unreachable.")

    # Ensure the disposable test database is migrated to head independently of test order.
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", pg_url.replace("%", "%%"))
    command.upgrade(cfg, "head")

    engine = create_engine(pg_url)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    application = create_app()

    def _override_db():
        with factory() as session:
            yield session

    application.dependency_overrides[get_db] = _override_db
    created_user_id: UUID | None = None
    try:
        with TestClient(application) as client:
            signup = client.post(
                "/api/auth/signup",
                json={
                    "email": "pg-phase3-test@example.com",
                    "password": "StrongPassword123!",
                    "name": "PG Test",
                },
            )
            assert signup.status_code == 201
            created_user_id = UUID(signup.json()["user"]["id"])
            headers = {"Authorization": f"Bearer {signup.json()['access_token']}"}

            # Verify regular signup stores NULL city on PostgreSQL.
            me_initial = client.get("/api/users/me", headers=headers)
            assert me_initial.status_code == 200
            assert me_initial.json()["profile"]["city"] is None

            # Profile update on PostgreSQL JSONB + Numeric columns.
            prof = client.patch(
                "/api/users/me/profile",
                json={"diet": "eggetarian", "allergens": ["egg", "dairy"], "default_budget": "650.00"},
                headers=headers,
            )
            assert prof.status_code == 200
            assert prof.json()["allergens"] == ["egg", "dairy"]

            # Create two addresses and atomically switch default.
            a1 = client.post(
                "/api/users/me/addresses",
                json={
                    "label": "Home",
                    "address_line": "1 MG Road",
                    "city": "Bengaluru",
                    "lat": 12.97,
                    "lng": 77.59,
                    "is_default": True,
                },
                headers=headers,
            ).json()["id"]
            a2 = client.post(
                "/api/users/me/addresses",
                json={
                    "label": "Office",
                    "address_line": "2 Whitefield",
                    "city": "Bengaluru",
                    "lat": 12.96,
                    "lng": 77.75,
                    "is_default": False,
                },
                headers=headers,
            ).json()["id"]

            promoted = client.patch(f"/api/users/me/addresses/{a2}/default", headers=headers)
            assert promoted.status_code == 200
            assert promoted.json()["is_default"] is True

            listed = client.get("/api/users/me/addresses", headers=headers).json()
            assert [a["id"] for a in listed if a["is_default"]] == [a2]

            # Direct DB check: partial unique index rejects second default row.
            with factory() as session:
                session.add(
                    UserAddress(
                        user_id=created_user_id,
                        label="Illegal Dup Default",
                        address_line="3 Road",
                        city="Bengaluru",
                        lat=12.98,
                        lng=77.60,
                        is_default=True,
                    )
                )
                with pytest.raises(IntegrityError):
                    session.commit()
                session.rollback()
    finally:
        application.dependency_overrides.clear()
        if created_user_id is not None:
            with factory() as session:
                session.execute(delete(UserAddress).where(UserAddress.user_id == created_user_id))
                session.execute(delete(Cart).where(Cart.user_id == created_user_id))
                session.execute(delete(UserProfile).where(UserProfile.user_id == created_user_id))
                session.execute(delete(User).where(User.id == created_user_id))
                session.commit()
        engine.dispose()
