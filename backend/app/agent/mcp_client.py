"""MCP tool client abstraction using the official Streamable HTTP SDK."""

import json
from typing import Any, Protocol

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.agent.types import ToolCallOutcome, ToolSpec


class MCPToolExecutor(Protocol):
    """Abstract MCP tool discovery and execution interface."""

    async def list_tools(self) -> list[ToolSpec]:
        ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolCallOutcome:
        ...


def _extract_mcp_payload(result: Any) -> dict[str, Any]:
    if getattr(result, "isError", False):
        text = " ".join(getattr(block, "text", "") for block in (result.content or []))
        return {"error": text.strip() or "Tool execution failed."}

    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict):
        return structured

    content = getattr(result, "content", None) or []
    if content and hasattr(content[0], "text"):
        raw_text = content[0].text
        try:
            parsed = json.loads(raw_text)
            if isinstance(parsed, dict):
                return parsed
            return {"data": parsed}
        except json.JSONDecodeError:
            return {"text": raw_text}
    return {}


class StreamableHTTPMCPExecutor:
    """Connects to the Twiggy /mcp endpoint forwarding the caller's Bearer JWT."""

    def __init__(self, *, server_url: str, bearer_token: str, timeout: float = 30.0) -> None:
        self._server_url = server_url
        self._bearer_token = bearer_token
        self._timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._bearer_token}"}

    async def list_tools(self) -> list[ToolSpec]:
        async with httpx.AsyncClient(headers=self._headers(), timeout=self._timeout) as hc:
            async with streamable_http_client(self._server_url, http_client=hc) as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    resp = await session.list_tools()
                    return [
                        ToolSpec(
                            name=tool.name,
                            description=tool.description or "",
                            input_schema=dict(tool.inputSchema or {"type": "object"}),
                        )
                        for tool in resp.tools
                    ]

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolCallOutcome:
        async with httpx.AsyncClient(headers=self._headers(), timeout=self._timeout) as hc:
            async with streamable_http_client(self._server_url, http_client=hc) as (r, w, _):
                async with ClientSession(r, w) as session:
                    await session.initialize()
                    result = await session.call_tool(name, arguments)
                    return ToolCallOutcome(
                        name=name,
                        arguments=dict(arguments),
                        is_error=bool(getattr(result, "isError", False)),
                        payload=_extract_mcp_payload(result),
                    )
