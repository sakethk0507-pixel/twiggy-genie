"""Health check response schemas."""

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Application liveness and database status response."""

    status: Literal["ok"]
    service: str
    environment: str
    database: Literal["connected", "unavailable"]


class DatabaseHealthResponse(BaseModel):
    """Database readiness probe response."""

    status: Literal["ok", "unavailable"]
    database: Literal["connected", "unavailable"]
