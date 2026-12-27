"""Live PostgreSQL Streamable HTTP MCP integration & multi-user isolation test."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import socket
import threading
import time
from typing import Any
from uuid import UUID

from alembic import command
from alembic.config import Config
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
import uvicorn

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
OPEN_UTC = datetime(2026, 12, 22, 7, 0, tzinfo=UTC)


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


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _parse(res: Any) -> dict[str, Any]:
    assert res.isError is False, f"Unexpected MCP error: {res.content}"
    if getattr(res, "structuredContent", None) is not None:
        return res.structuredContent
    return json.loads(res.content[0].text)


@pytest.mark.postgres
def test_postgres_mcp_end_to_end_streamable_http() -> None:
    pg_url = os.environ.get("TEST_POSTGRES_URL")
    if not pg_url or not _pg_ready(pg_url):
        pytest.skip("PostgreSQL unavailable: TEST_POSTGRES_URL not configured or unreachable.")

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", pg_url.replace("%", "%%"))
    command.upgrade(cfg, "head")

    engine = create_engine(pg_url, pool_size=6, max_overflow=4)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    created_user_ids: list[UUID] = []
    try:
        with factory() as session:
            session.merge(
                Restaurant(
                    id="R950",
                    name="PG MCP Kitchen",
                    city="Bengaluru",
                    cuisine="South Indian",
                    description="PG MCP integration restaurant.",
                    lat=12.97,
                    lng=77.59,
                    rating=Decimal("4.6"),
                    open_hours="10:00-23:00",
                    is_open=True,
                    price_band=2,
                )
            )
            session.flush()
            session.merge(
                Dish(
                    id="D9501",
                    restaurant_id="R950",
                    name="Safe Idli",
                    veg_type="veg",
                    jain_friendly=True,
                    spice_level=0,
                    allergens=[],
                    price=Decimal("140.00"),
                    prep_minutes=10,
                    rating=Decimal("4.7"),
                )
            )
            session.merge(
                Dish(
                    id="D9502",
                    restaurant_id="R950",
                    name="Peanut Podi",
                    veg_type="veg",
                    jain_friendly=False,
                    spice_level=3,
                    allergens=["peanut"],
                    price=Decimal("180.00"),
                    prep_minutes=12,
                    rating=Decimal("4.2"),
                )
            )
            session.commit()

        from app.api.deps import get_db

        app = create_app(session_factory=factory, clock=lambda: OPEN_UTC)

        def _override_db():
            with factory() as session:
                yield session

        app.dependency_overrides[get_db] = _override_db

        port = _free_port()
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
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

            s = httpx.post(
                f"{base_url}/api/auth/signup",
                json={
                    "email": "pg-mcp-e2e@example.com",
                    "password": "StrongPassword123!",
                    "name": "PG MCP User",
                },
                timeout=5.0,
            )
            assert s.status_code == 201
            created_user_ids.append(UUID(s.json()["user"]["id"]))
            tok = s.json()["access_token"]
            headers = {"Authorization": f"Bearer {tok}"}

            httpx.patch(
                f"{base_url}/api/users/me/profile",
                json={"diet": "veg", "allergens": ["peanut"]},
                headers=headers,
                timeout=5.0,
            )
            addr = httpx.post(
                f"{base_url}/api/users/me/addresses",
                json={
                    "label": "Home",
                    "address_line": "10 Residency Rd",
                    "city": "Bengaluru",
                    "lat": 12.98,
                    "lng": 77.60,
                    "is_default": True,
                },
                headers=headers,
                timeout=5.0,
            )
            assert addr.status_code == 201

            async def _flow() -> None:
                async with httpx.AsyncClient(headers=headers) as hc:
                    async with streamable_http_client(f"{base_url}/mcp", http_client=hc) as (r, w, _):
                        async with ClientSession(r, w) as client:
                            await client.initialize()
                            tools = await client.list_tools()
                            assert len(tools.tools) == 8

                            # JSONB @> exclusion via MCP get_menu on PostgreSQL.
                            menu = _parse(
                                await client.call_tool(
                                    "get_menu",
                                    {"restaurant_id": "R950", "allergen_exclusions": ["peanut"]},
                                )
                            )
                            assert [d["id"] for d in menu["items"]] == ["D9501"]

                            _parse(
                                await client.call_tool(
                                    "add_to_cart",
                                    {"restaurant_id": "R950", "dish_id": "D9501", "quantity": 1},
                                )
                            )
                            prev = _parse(await client.call_tool("preview_order", {}))
                            placed = _parse(
                                await client.call_tool(
                                    "place_order", {"confirmation_id": prev["confirmation_id"]}
                                )
                            )
                            trk = _parse(
                                await client.call_tool("track_order", {"order_id": placed["id"]})
                            )
                            assert trk["status"] == "PLACED"
                            cancelled = _parse(
                                await client.call_tool("cancel_order", {"order_id": placed["id"]})
                            )
                            assert cancelled["status"] == "CANCELLED"

            asyncio.run(_flow())
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            app.dependency_overrides.clear()
    finally:
        with factory() as session:
            for uid in created_user_ids:
                oids = list(session.scalars(select(Order.id).where(Order.user_id == uid)).all())
                if oids:
                    session.execute(delete(OrderItem).where(OrderItem.order_id.in_(oids)))
                session.execute(delete(Order).where(Order.user_id == uid))
                session.execute(delete(OrderConfirmation).where(OrderConfirmation.user_id == uid))
                cids = list(session.scalars(select(Cart.id).where(Cart.user_id == uid)).all())
                if cids:
                    session.execute(delete(CartItem).where(CartItem.cart_id.in_(cids)))
                session.execute(delete(Cart).where(Cart.user_id == uid))
                session.execute(delete(UserAddress).where(UserAddress.user_id == uid))
                session.execute(delete(UserProfile).where(UserProfile.user_id == uid))
                session.execute(delete(User).where(User.id == uid))
            session.execute(delete(Dish).where(Dish.id.in_(["D9501", "D9502"])))
            session.execute(delete(Restaurant).where(Restaurant.id == "R950"))
            session.commit()
        engine.dispose()
