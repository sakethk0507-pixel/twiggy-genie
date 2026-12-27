"""Provider-independent Genie AI ordering agent loop with SSE event streaming."""

from collections.abc import AsyncIterator
import logging
from typing import Any

from app.agent.llm_provider import LLMProvider
from app.agent.mcp_client import MCPToolExecutor
from app.agent.prompts import build_system_prompt
from app.agent.types import AgentEvent, AgentMessage, ToolCallOutcome

logger = logging.getLogger(__name__)


class GenieAgentOrchestrator:
    """Runs structured tool-calling loops over MCP tools for an authenticated user."""

    def __init__(
        self,
        *,
        llm_provider: LLMProvider,
        mcp_executor: MCPToolExecutor,
        max_tool_steps: int = 8,
    ) -> None:
        self._llm = llm_provider
        self._mcp = mcp_executor
        self._max_tool_steps = max_tool_steps

    async def run_stream(
        self,
        *,
        user_message: str,
        user_profile: dict[str, Any],
        history: list[AgentMessage] | None = None,
    ) -> AsyncIterator[AgentEvent]:
        """Yield structured SSE events while executing the bounded tool-calling loop."""
        system_prompt = build_system_prompt(user_profile)
        messages: list[AgentMessage] = list(history or [])
        messages.append(AgentMessage(role="user", text=user_message))

        try:
            tools = await self._mcp.list_tools()
        except Exception:
            yield AgentEvent(
                event="error",
                data={"detail": "Unable to load ordering tools from MCP server."},
            )
            return

        allowed_tool_names = {tool.name for tool in tools}
        has_prior_assistant = any(msg.role == "assistant" for msg in (history or []))
        preview_called_this_turn = False
        total_tool_calls = 0

        for _step in range(self._max_tool_steps):
            try:
                llm_response = await self._llm.generate(
                    system_prompt=system_prompt,
                    messages=messages,
                    tools=tools,
                )
            except Exception as exc:
                logger.warning("Agent LLM generation failed: %s", type(exc).__name__)
                yield AgentEvent(
                    event="error",
                    data={"detail": "The AI assistant encountered an error generating a response."},
                )
                return

            if not llm_response.tool_calls:
                chunks = llm_response.text_chunks or (
                    [llm_response.text] if llm_response.text else []
                )
                for chunk in chunks:
                    if chunk:
                        yield AgentEvent(event="delta", data={"text": chunk})
                yield AgentEvent(
                    event="done",
                    data={
                        "text": llm_response.text or "",
                        "tool_calls_count": total_tool_calls,
                        "stop_reason": "completed",
                    },
                )
                return

            messages.append(
                AgentMessage(
                    role="assistant",
                    text=llm_response.text,
                    tool_calls=list(llm_response.tool_calls),
                )
            )
            outcomes: list[ToolCallOutcome] = []

            for call in llm_response.tool_calls:
                total_tool_calls += 1
                yield AgentEvent(
                    event="tool_call",
                    data={"name": call.name, "arguments": dict(call.arguments)},
                )

                if call.name not in allowed_tool_names:
                    outcome = ToolCallOutcome(
                        name=call.name,
                        arguments=dict(call.arguments),
                        is_error=True,
                        payload={"error": f"Unknown tool '{call.name}'."},
                    )
                elif "user_id" in call.arguments:
                    outcome = ToolCallOutcome(
                        name=call.name,
                        arguments=dict(call.arguments),
                        is_error=True,
                        payload={
                            "error": "Caller-supplied user_id is not permitted; identity comes from JWT."
                        },
                    )
                elif call.name == "place_order" and (
                    not has_prior_assistant or preview_called_this_turn
                ):
                    outcome = ToolCallOutcome(
                        name=call.name,
                        arguments=dict(call.arguments),
                        is_error=True,
                        payload={
                            "error": (
                                "Order placement requires explicit user confirmation in a "
                                "subsequent message after presenting the order preview."
                            )
                        },
                    )
                else:
                    try:
                        outcome = await self._mcp.call_tool(call.name, dict(call.arguments))
                    except Exception:
                        outcome = ToolCallOutcome(
                            name=call.name,
                            arguments=dict(call.arguments),
                            is_error=True,
                            payload={"error": f"Tool '{call.name}' failed unexpectedly."},
                        )
                    if call.name == "preview_order" and not outcome.is_error:
                        preview_called_this_turn = True

                outcomes.append(outcome)
                yield AgentEvent(
                    event="tool_result",
                    data={
                        "name": outcome.name,
                        "is_error": outcome.is_error,
                        "result": outcome.payload,
                    },
                )

            messages.append(AgentMessage(role="tool", tool_results=outcomes))

        yield AgentEvent(
            event="done",
            data={
                "text": "I reached the maximum number of tool steps for this request. Please clarify or try again.",
                "tool_calls_count": total_tool_calls,
                "stop_reason": "max_steps",
            },
        )
