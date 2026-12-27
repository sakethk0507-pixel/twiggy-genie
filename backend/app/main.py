"""FastAPI application factory with mounted Streamable HTTP MCP server at /mcp."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.routes.agent import router as agent_router
from app.api.routes.auth import router as auth_router
from app.api.routes.cart import router as cart_router
from app.api.routes.eval import router as eval_router
from app.api.routes.health import router as health_router
from app.api.routes.menu import router as menu_router
from app.api.routes.orders import router as orders_router
from app.api.routes.restaurants import router as restaurants_router
from app.api.routes.users import router as users_router
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.mcp.auth import MCPAuthMiddleware
from app.mcp.context import SessionFactory
from app.mcp.server import create_mcp_server


class _MCPDispatchMiddleware:
    """Route /mcp and /mcp/ directly to the authenticated MCP ASGI app without 307 redirects."""

    def __init__(self, app: ASGIApp, mcp_asgi_app: ASGIApp) -> None:
        self._app = app
        self._mcp_asgi_app = mcp_asgi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") in {"/mcp", "/mcp/"}:
            normalized_scope = dict(scope)
            normalized_scope["path"] = "/mcp"
            await self._mcp_asgi_app(normalized_scope, receive, send)
            return
        await self._app(scope, receive, send)


def _default_session_factory() -> SessionFactory:
    # Lazily resolve get_session_factory() so tests that reset DB cache never hit a stale engine.
    return lambda: get_session_factory()()


def create_app(
    *,
    session_factory: SessionFactory | None = None,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """Construct and configure the Twiggy Commerce API + MCP server application."""
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    resolved_factory = session_factory if session_factory is not None else _default_session_factory()
    mcp_server = create_mcp_server(resolved_factory, clock=clock)
    mcp_http_app = mcp_server.streamable_http_app()
    authenticated_mcp_app = MCPAuthMiddleware(mcp_http_app, session_factory=resolved_factory)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        async with mcp_server.session_manager.run():
            yield

    application = FastAPI(
        title=settings.app_name,
        version="0.6.0",
        description=(
            "Twiggy Genie Commerce API — authentication, dietary profiles, delivery addresses, "
            "restaurant discovery, menus, carts, confirmation-gated order placement, lifecycle, "
            "Streamable HTTP MCP server at /mcp, and Gemini-powered Genie agent at /api/agent/chat."
        ),
        lifespan=lifespan,
    )
    application.include_router(health_router)

    @application.get("/", tags=["health"], include_in_schema=False)
    def root() -> dict[str, str]:
        return {
            "service": settings.app_name,
            "status": "ok",
            "docs": "/docs",
            "health": "/health",
            "health_db": "/health/db",
            "mcp": "/mcp",
        }
    application.include_router(auth_router)
    application.include_router(users_router)
    application.include_router(eval_router)
    application.include_router(restaurants_router)
    application.include_router(menu_router)
    application.include_router(cart_router)
    application.include_router(orders_router)
    application.include_router(agent_router)
    cors_origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if cors_origins:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )
    application.add_middleware(_MCPDispatchMiddleware, mcp_asgi_app=authenticated_mcp_app)
    return application


app = create_app()
