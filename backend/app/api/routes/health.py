"""Health and database readiness endpoints."""

from fastapi import APIRouter, Response, status

from app.core.config import get_settings
from app.db.session import check_db_connection
from app.schemas.health import DatabaseHealthResponse, HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    """Return service liveness metadata and current database connectivity."""
    settings = get_settings()
    db_ok = check_db_connection()
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        environment=settings.app_env,
        database="connected" if db_ok else "unavailable",
    )


@router.get("/health/db", response_model=DatabaseHealthResponse)
def database_health_check(response: Response) -> DatabaseHealthResponse:
    """Return 200 when the database responds to SELECT 1, else 503."""
    if check_db_connection():
        return DatabaseHealthResponse(status="ok", database="connected")

    response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return DatabaseHealthResponse(status="unavailable", database="unavailable")
