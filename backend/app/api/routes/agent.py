"""Streaming SSE chat route for the Genie AI ordering agent."""

from collections.abc import AsyncIterator
import json

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.agent.llm_provider import GeminiLLMProvider, LLMProvider
from app.agent.mcp_client import MCPToolExecutor, StreamableHTTPMCPExecutor
from app.agent.orchestrator import GenieAgentOrchestrator
from app.agent.types import AgentMessage
from app.api.deps import bearer_scheme, get_current_user
from app.core.config import get_settings
from app.core.exceptions import ResourceNotFoundError
from app.db.session import get_db
from app.models import User
from app.schemas.agent import AgentChatRequest
from app.schemas.common import ErrorResponse
from app.services.user_service import get_user_profile

router = APIRouter(
    prefix="/api/agent",
    tags=["agent"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Missing, invalid, or expired Bearer JWT.",
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": ErrorResponse,
            "description": "GEMINI_API_KEY is not configured.",
        },
    },
)


def get_llm_provider() -> LLMProvider | None:
    """Resolve the configured LLMProvider, or None if GEMINI_API_KEY is unset."""
    settings = get_settings()
    if not settings.gemini_api_key or not settings.gemini_api_key.strip():
        return None
    return GeminiLLMProvider(api_key=settings.gemini_api_key, model=settings.gemini_model)


def get_mcp_executor(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> MCPToolExecutor:
    """Create a Streamable HTTP MCP executor forwarding the caller's Bearer JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    settings = get_settings()
    return StreamableHTTPMCPExecutor(
        server_url=settings.mcp_server_url,
        bearer_token=credentials.credentials,
    )


def _format_sse(event_name: str, data: dict) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post(
    "/chat",
    summary="Stream a Genie AI food-ordering conversation turn (SSE)",
    description=(
        "Streams Server-Sent Events (`tool_call`, `tool_result`, `delta`, `done`, `error`). "
        "Executes all food-commerce actions strictly through the authenticated `/mcp` server "
        "using the caller's Bearer JWT. Never accepts `system` or `tool` roles from client history."
    ),
    response_class=StreamingResponse,
)
async def chat_stream(
    payload: AgentChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    llm_provider: LLMProvider | None = Depends(get_llm_provider),
    mcp_executor: MCPToolExecutor = Depends(get_mcp_executor),
) -> StreamingResponse:
    if llm_provider is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GEMINI_API_KEY is not configured on this server.",
        )
    try:
        profile = get_user_profile(db, current_user.id)
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from exc

    profile_context = {
        "diet": profile.diet,
        "allergens": list(profile.allergens),
        "city": profile.city,
        "default_budget": f"{profile.default_budget:.2f}" if profile.default_budget is not None else None,
    }
    history = [AgentMessage(role=item.role, text=item.text) for item in payload.history]
    settings = get_settings()

    orchestrator = GenieAgentOrchestrator(
        llm_provider=llm_provider,
        mcp_executor=mcp_executor,
        max_tool_steps=settings.agent_max_tool_steps,
    )

    async def _event_stream() -> AsyncIterator[str]:
        async for ev in orchestrator.run_stream(
            user_message=payload.message,
            user_profile=profile_context,
            history=history,
        ):
            yield _format_sse(ev.event, ev.data)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
