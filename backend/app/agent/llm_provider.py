"""LLM provider abstraction and Gemini API implementation (google-genai SDK)."""

import asyncio
import logging
import re
from typing import Any, Protocol

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.agent.types import AgentMessage, LLMResponse, ToolCallRequest, ToolSpec

logger = logging.getLogger(__name__)
_RETRY_DELAY_RE = re.compile(r"retry\s+in\s+([0-9]+(?:\.[0-9]+)?)s", re.IGNORECASE)


class LLMProvider(Protocol):
    """Provider-independent interface so business logic never depends on Gemini directly."""

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[AgentMessage],
        tools: list[ToolSpec],
    ) -> LLMResponse:
        ...


def normalize_json_schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert MCP/Pydantic JSON Schema into Gemini-compatible OpenAPI schema subset."""

    def _clean(node: Any) -> Any:
        if not isinstance(node, dict):
            return node

        # Flatten Pydantic nullable unions like anyOf: [{type: "string"}, {type: "null"}]
        any_of = node.get("anyOf")
        if isinstance(any_of, list):
            non_null = [item for item in any_of if not (isinstance(item, dict) and item.get("type") == "null")]
            has_null = len(non_null) < len(any_of)
            if len(non_null) == 1 and isinstance(non_null[0], dict):
                merged = _clean(non_null[0])
                if "description" in node and "description" not in merged:
                    merged["description"] = node["description"]
                if has_null:
                    merged["nullable"] = True
                return merged

        cleaned: dict[str, Any] = {}
        for key, value in node.items():
            if key in {"$schema", "title", "additionalProperties", "default"}:
                continue
            if key == "properties" and isinstance(value, dict):
                cleaned["properties"] = {
                    prop_name: _clean(prop_schema)
                    for prop_name, prop_schema in value.items()
                }
            elif key == "items":
                cleaned["items"] = _clean(value)
            elif key == "anyOf" and isinstance(value, list):
                cleaned["anyOf"] = [_clean(item) for item in value]
            else:
                cleaned[key] = value
        return cleaned

    result = _clean(schema)
    if isinstance(result, dict) and "type" not in result:
        result["type"] = "object"
    return result


def _to_gemini_contents(messages: list[AgentMessage]) -> list[types.Content]:
    contents: list[types.Content] = []
    for msg in messages:
        if msg.role == "user":
            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=msg.text or "")],
                )
            )
        elif msg.role == "assistant":
            parts: list[types.Part] = []
            if msg.text:
                parts.append(types.Part.from_text(text=msg.text))
            for tc in msg.tool_calls:
                part_kwargs: dict[str, Any] = {
                    "function_call": types.FunctionCall(
                        name=tc.name,
                        args=dict(tc.arguments),
                    )
                }
                if tc.thought_signature is not None:
                    part_kwargs["thought_signature"] = tc.thought_signature
                parts.append(types.Part(**part_kwargs))
            if parts:
                contents.append(types.Content(role="model", parts=parts))
        elif msg.role == "tool":
            parts = []
            for outcome in msg.tool_results:
                # Explicitly wrap external tool data to help isolate untrusted text from instructions.
                envelope = {
                    "untrusted_external_data": True,
                    "tool": outcome.name,
                    "is_error": outcome.is_error,
                    "result": outcome.payload,
                }
                parts.append(
                    types.Part.from_function_response(
                        name=outcome.name,
                        response=envelope,
                    )
                )
            if parts:
                contents.append(types.Content(role="user", parts=parts))
    return contents


class GeminiLLMProvider:
    """Google Gemini API provider using official google-genai SDK structured tool calling."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gemini-3.5-flash-lite",
        max_rate_limit_retries: int = 3,
    ) -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._max_rate_limit_retries = max_rate_limit_retries

    async def generate(
        self,
        *,
        system_prompt: str,
        messages: list[AgentMessage],
        tools: list[ToolSpec],
    ) -> LLMResponse:
        declarations = [
            types.FunctionDeclaration(
                name=tool.name,
                description=tool.description,
                parameters_json_schema=normalize_json_schema_for_gemini(tool.input_schema),
            )
            for tool in tools
        ]
        config = types.GenerateContentConfig(
            system_instruction=system_prompt,
            tools=[types.Tool(function_declarations=declarations)] if declarations else None,
            temperature=0.2,
        )
        contents = _to_gemini_contents(messages)

        response = None
        for attempt in range(self._max_rate_limit_retries + 1):
            try:
                response = await self._client.aio.models.generate_content(
                    model=self._model,
                    contents=contents,
                    config=config,
                )
                break
            except genai_errors.APIError as exc:
                if getattr(exc, "code", None) != 429 or attempt >= self._max_rate_limit_retries:
                    raise
                match = _RETRY_DELAY_RE.search(str(exc))
                wait_s = min(float(match.group(1)) + 1.0, 65.0) if match else min(15.0 * (attempt + 1), 60.0)
                logger.warning(
                    "Gemini 429 rate limit hit (attempt %d/%d); retrying in %.1fs",
                    attempt + 1,
                    self._max_rate_limit_retries,
                    wait_s,
                )
                await asyncio.sleep(wait_s)

        text_parts: list[str] = []
        tool_calls: list[ToolCallRequest] = []

        candidates = getattr(response, "candidates", None) or []
        if candidates and getattr(candidates[0], "content", None):
            for part in candidates[0].content.parts or []:
                if getattr(part, "function_call", None) is not None:
                    fc = part.function_call
                    tool_calls.append(
                        ToolCallRequest(
                            name=fc.name,
                            arguments=dict(fc.args or {}),
                            thought_signature=getattr(part, "thought_signature", None),
                        )
                    )
                elif getattr(part, "text", None):
                    text_parts.append(part.text)

        full_text = "".join(text_parts) if text_parts else None
        return LLMResponse(
            text=full_text,
            tool_calls=tool_calls,
            text_chunks=text_parts,
        )
