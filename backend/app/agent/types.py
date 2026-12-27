"""Provider-independent types for agent conversations, tool calls, and SSE events."""

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class ToolSpec:
    """Normalized tool definition exposed to any LLM provider."""

    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCallRequest:
    """Structured tool invocation requested by the LLM."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    # Optional opaque provider signature (e.g. Gemini 3.x thought_signature) echoed back on turn N+1.
    thought_signature: bytes | None = None


@dataclass(frozen=True)
class ToolCallOutcome:
    """Result returned by executing a tool through MCP."""

    name: str
    arguments: dict[str, Any]
    is_error: bool
    payload: dict[str, Any]


@dataclass(frozen=True)
class AgentMessage:
    """Single provider-neutral turn inside the agent loop."""

    role: Literal["user", "assistant", "tool"]
    text: str | None = None
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    tool_results: list[ToolCallOutcome] = field(default_factory=list)


@dataclass(frozen=True)
class LLMResponse:
    """Structured response produced by an LLMProvider step."""

    text: str | None = None
    tool_calls: list[ToolCallRequest] = field(default_factory=list)
    text_chunks: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AgentEvent:
    """Server-sent event emitted by GenieAgentOrchestrator."""

    event: Literal["tool_call", "tool_result", "delta", "done", "error"]
    data: dict[str, Any]
