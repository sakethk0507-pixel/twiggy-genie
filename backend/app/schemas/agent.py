"""Schemas for the Genie streaming chat endpoint."""

from typing import Literal

from pydantic import Field, field_validator

from app.schemas.common import StrictModel, validate_non_empty_text


class ChatHistoryItem(StrictModel):
    """Prior user/assistant conversation turn (never trusts system or tool roles from client)."""

    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        return validate_non_empty_text(value, "text")


class AgentChatRequest(StrictModel):
    """Natural-language food-ordering chat request."""

    message: str = Field(min_length=1, max_length=4000)
    history: list[ChatHistoryItem] = Field(default_factory=list, max_length=30)

    @field_validator("message")
    @classmethod
    def clean_message(cls, value: str) -> str:
        return validate_non_empty_text(value, "message")
