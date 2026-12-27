"""Request-scoped MCP identity context and safe synchronous service execution helpers."""

from collections.abc import Callable
from contextvars import ContextVar
from typing import TypeVar
from uuid import UUID

from mcp.server.fastmcp.exceptions import ToolError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.models import User

SessionFactory = Callable[[], Session]
ClockFunc = Callable[[], object]
T = TypeVar("T")

# Request-scoped only — NEVER use module-level mutable user globals.
current_mcp_user_id: ContextVar[UUID | None] = ContextVar("current_mcp_user_id", default=None)


def require_authenticated_user_id() -> UUID:
    """Capture the authenticated user UUID from the current async request context.

    Must be called in the async tool coroutine BEFORE dispatching synchronous work
    to a worker thread.
    """
    user_id = current_mcp_user_id.get()
    if user_id is None:
        raise ToolError("Authentication required.")
    return user_id


def run_for_active_user(
    session_factory: SessionFactory,
    user_id: UUID,
    action: Callable[[Session, UUID], T],
) -> T:
    """Execute a synchronous commerce service call with active-user revalidation.

    Always opens and closes its own database session and converts domain errors
    into safe MCP ToolError exceptions without exposing tracebacks or internals.
    """
    try:
        with session_factory() as session:
            active_id = session.scalar(
                select(User.id).where(User.id == user_id, User.is_active.is_(True))
            )
            if active_id is None:
                raise ToolError("Authentication failed: account is inactive or not found.")
            return action(session, active_id)
    except ToolError:
        raise
    except AppError as exc:
        raise ToolError(exc.message) from exc
    except Exception as exc:
        raise ToolError("An unexpected error occurred while processing the request.") from exc
