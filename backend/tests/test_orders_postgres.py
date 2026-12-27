"""Live PostgreSQL concurrency, row-locking, and JSONB menu exclusion tests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
import os
from pathlib import Path
import socket
import threading
import time
from uuid import UUID

from alembic import command
from alembic.config import Config
import httpx
import pytest
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
import uvicorn

from app.api.deps import get_clock
from app.db.session import get_db
from app.main import create_app
from app.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    UserAddress,
    UserProfile,
)

BACKEND_DIR = Path(__file__).resolve().parents[1]
OPEN_UTC = datetime(2026, 12, 22, 7, 0, tzinfo=UTC)  # 12:30 IST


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
def test_postgres_concurrent_order_placement_creates_at_most_one_order() -> None:
    pg_url = os.environ.get("TEST_POSTGRES_URL")
    if not pg_url or not _pg_ready(pg_url):
        pytest.skip("PostgreSQL unavailable: TEST_POSTGRES_URL not configured or unreachable.")

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", pg_url.replace("%", "%%"))
    command.upgrade(cfg, "head")

    engine = create_engine(pg_url, pool_size=6, max_overflow=4)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    application = create_app()

    def _override_db():
        with factory() as session:
            yield session

    application.dependency_overrides[get_db] = _override_db
    application.dependency_overrides[get_clock] = lambda: OPEN_UTC

    created_user_id: UUID | None = None
    try:
        with factory() as session:
            session.merge(
                Restaurant(
                    id="R901",
                    name="PG Concurrency Kitchen",
                    city="Bengaluru",
                    cuisine="South Indian",
                    description="Concurrency test restaurant.",
                    lat=12.97,
                    lng=77.59,
                    rating=Decimal("4.5"),
                    open_hours="10:00-23:00",
                    is_open=True,
                    price_band=2,
                )
            )
            session.flush()
            session.merge(
                Dish(
                    id="D9001",
                    restaurant_id="R901",
                    name="Safe Dosa",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=0,
                    allergens=[],
                    price=Decimal("150.00"),
                    prep_minutes=10,
                    rating=Decimal("4.5"),
                )
            )
            session.merge(
                Dish(
                    id="D9002",
                    restaurant_id="R901",
                    name="Peanut Dosa",
                    veg_type="veg",
                    jain_friendly=False,
                    spice_level=2,
                    allergens=["peanut"],
                    price=Decimal("180.00"),
                    prep_minutes=12,
                    rating=Decimal("4.2"),
                )
            )
            session.commit()

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        server = uvicorn.Server(
            uvicorn.Config(application, host="127.0.0.1", port=port, log_level="warning")
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.time() + 10.0
            while time.time() < deadline:
                try:
                    if httpx.get(f"{base_url}/health", timeout=0.5).status_code == 200:
                        break
                except httpx.HTTPError:
                    time.sleep(0.05)

            with httpx.Client(base_url=base_url, timeout=5.0) as client:
                # Verify PostgreSQL JSONB allergen exclusion query works accurately.
                menu = client.get(
                    "/api/restaurants/R901/menu",
                    params=[("allergen_exclusions", "peanut")],
                )
                assert menu.status_code == 200
                assert [d["id"] for d in menu.json()["items"]] == ["D9001"]

                signup = client.post(
                    "/api/auth/signup",
                    json={
                        "email": "pg-race@example.com",
                        "password": "StrongPassword123!",
                        "name": "Race Tester",
                    },
                )
                assert signup.status_code == 201
                created_user_id = UUID(signup.json()["user"]["id"])
                headers = {"Authorization": f"Bearer {signup.json()['access_token']}"}

                addr = client.post(
                    "/api/users/me/addresses",
                    json={
                        "label": "Home",
                        "address_line": "1 MG Road",
                        "city": "Bengaluru",
                        "lat": 12.98,
                        "lng": 77.60,
                        "is_default": True,
                    },
                    headers=headers,
                )
                assert addr.status_code == 201

                addr_id = addr.json()["id"]

                assert (
                    client.post(
                        "/api/cart/items",
                        json={"dish_id": "D9001", "quantity": 1},
                        headers=headers,
                    ).status_code
                    == 200
                )
                # Sub-0.000001 lat & lng edits must invalidate confirmation on PostgreSQL double precision.
                cid_lat = client.post("/api/orders/preview", json={}, headers=headers).json()[
                    "confirmation_id"
                ]
                assert (
                    client.patch(
                        f"/api/users/me/addresses/{addr_id}",
                        json={"lat": 12.98 + 0.0000004},
                        headers=headers,
                    ).status_code
                    == 200
                )
                assert (
                    client.post(
                        "/api/orders/place",
                        json={"confirmation_id": cid_lat},
                        headers=headers,
                    ).status_code
                    == 409
                )

                cid_lng = client.post("/api/orders/preview", json={}, headers=headers).json()[
                    "confirmation_id"
                ]
                assert (
                    client.patch(
                        f"/api/users/me/addresses/{addr_id}",
                        json={"lng": 77.60 + 0.0000004},
                        headers=headers,
                    ).status_code
                    == 200
                )
                assert (
                    client.post(
                        "/api/orders/place",
                        json={"confirmation_id": cid_lng},
                        headers=headers,
                    ).status_code
                    == 409
                )

                confirmation_id = client.post("/api/orders/preview", json={}, headers=headers).json()[
                    "confirmation_id"
                ]
                assert confirmation_id is not None

            def _attempt_place(_idx: int) -> int:
                with httpx.Client(base_url=base_url, timeout=5.0) as worker_client:
                    resp = worker_client.post(
                        "/api/orders/place",
                        json={"confirmation_id": confirmation_id},
                        headers=headers,
                    )
                    return resp.status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses = sorted(pool.map(_attempt_place, [1, 2]))

            assert statuses == [201, 409]
        finally:
            server.should_exit = True
            thread.join(timeout=5)

        with factory() as session:
            order_count = session.scalar(
                select(func.count())
                .select_from(Order)
                .where(Order.user_id == created_user_id)
            )
            assert order_count == 1
    finally:
        application.dependency_overrides.clear()
        with factory() as session:
            if created_user_id is not None:
                order_ids = list(
                    session.scalars(select(Order.id).where(Order.user_id == created_user_id)).all()
                )
                if order_ids:
                    session.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                session.execute(delete(Order).where(Order.user_id == created_user_id))
                session.execute(
                    delete(OrderConfirmation).where(OrderConfirmation.user_id == created_user_id)
                )
                cart_ids = list(
                    session.scalars(select(Cart.id).where(Cart.user_id == created_user_id)).all()
                )
                if cart_ids:
                    session.execute(delete(CartItem).where(CartItem.cart_id.in_(cart_ids)))
                session.execute(delete(Cart).where(Cart.user_id == created_user_id))
                session.execute(delete(UserAddress).where(UserAddress.user_id == created_user_id))
                session.execute(delete(UserProfile).where(UserProfile.user_id == created_user_id))
                session.execute(delete(User).where(User.id == created_user_id))
            session.execute(delete(Dish).where(Dish.id.in_(["D9001", "D9002"])))
            session.execute(delete(Restaurant).where(Restaurant.id == "R901"))
            session.commit()
        engine.dispose()
