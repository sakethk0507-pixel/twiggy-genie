"""Streamable HTTP ASGI authentication middleware for the Twiggy MCP Server."""

import json
from uuid import UUID

import anyio
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.deps import authenticate_bearer_token
from app.core.exceptions import InvalidAccessTokenError
from app.mcp.context import SessionFactory, current_mcp_user_id


def _extract_bearer_token(scope: Scope) -> str | None:
    headers = scope.get("headers") or []
    auth_value: str | None = None
    for raw_key, raw_val in headers:
        if raw_key.lower() == b"authorization":
            auth_value = raw_val.decode("latin-1").strip()
            break
    if not auth_value:
        return None
    parts = auth_value.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


async def _send_unauthorized(send: Send, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 401,
            "headers": [
                (b"content-type", b"application/json"),
                (b"www-authenticate", b"Bearer"),
                (b"content-length", str(len(body)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _authenticate_sync(session_factory: SessionFactory, token: str) -> UUID:
    with session_factory() as session:
        user = authenticate_bearer_token(token, session)
        return user.id


class MCPAuthMiddleware:
    """Authenticates every HTTP request to /mcp via the existing JWT + active-user check.

    Sets `current_mcp_user_id` strictly for the duration of that single request and
    always resets it in `finally`. Never uses FastAPI `dependency_overrides` implicitly.
    """

    def __init__(self, app: ASGIApp, session_factory: SessionFactory) -> None:
        self._app = app
        self._session_factory = session_factory

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        token = _extract_bearer_token(scope)
        if token is None:
            await _send_unauthorized(send, "Authentication credentials were not provided.")
            return

        try:
            user_id = await anyio.to_thread.run_sync(
                _authenticate_sync,
                self._session_factory,
                token,
            )
        except InvalidAccessTokenError as exc:
            await _send_unauthorized(send, exc.message)
            return

        ctx_token = current_mcp_user_id.set(user_id)
        try:
            await self._app(scope, receive, send)
        finally:
            current_mcp_user_id.reset(ctx_token)
