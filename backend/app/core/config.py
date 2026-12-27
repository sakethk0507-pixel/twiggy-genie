"""Environment-based application configuration."""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = REPO_ROOT / ".env"
DEFAULT_DATASET_DIR = REPO_ROOT / "twiggy_genie_v1"


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=DEFAULT_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="Twiggy Commerce API")
    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")
    app_timezone: str = Field(default="Asia/Kolkata")

    # No hardcoded credentials: must be provided via environment or .env.
    database_url: str = Field(..., min_length=1)
    db_connect_timeout_seconds: int = Field(default=10, ge=1, le=30)

    # Points directly at the untouched source dataset directory.
    dataset_dir: Path = Field(default=DEFAULT_DATASET_DIR)

    # Domain policy defaults.
    order_confirmation_ttl_seconds: int = Field(default=300, ge=30, le=3600)
    high_value_reconfirm_threshold: Decimal = Field(default=Decimal("2000.00"), ge=Decimal("0"))
    avg_delivery_speed_kmh: float = Field(default=25.0, gt=0.0, le=120.0)
    delivery_fee: Decimal = Field(default=Decimal("40.00"), ge=Decimal("0"))
    tax_rate: Decimal = Field(default=Decimal("0.05"), ge=Decimal("0"), le=Decimal("1"))

    # Authentication & JWT (no hardcoded secret default).
    jwt_secret_key: str = Field(..., min_length=32)
    jwt_algorithm: str = Field(default="HS256")
    jwt_issuer: str = Field(default="twiggy-commerce-api", min_length=1, max_length=128)
    jwt_audience: str = Field(default="twiggy-genie-api", min_length=1, max_length=128)
    jwt_access_token_expire_minutes: int = Field(default=60, ge=1, le=10080)

    # Argon2id password hashing parameters.
    argon2_time_cost: int = Field(default=2, ge=1, le=10)
    argon2_memory_cost_kib: int = Field(default=65536, ge=8192, le=1048576)
    argon2_parallelism: int = Field(default=1, ge=1, le=16)

    # Fail-closed by default; enable explicitly in development/eval environments only.
    enable_eval_token_endpoint: bool = Field(default=False)
    enable_order_simulator: bool = Field(default=False)

    # MCP Streamable HTTP DNS rebinding protection allowlist (comma-separated).
    mcp_allowed_hosts: str = Field(default="127.0.0.1:*,localhost:*,[::1]:*")

    # AI ordering agent (Gemini API; optional so non-agent APIs/tests run without a key).
    gemini_api_key: str | None = Field(default=None)
    gemini_model: str = Field(default="gemini-3.5-flash-lite", min_length=1, max_length=128)
    agent_max_tool_steps: int = Field(default=8, ge=1, le=20)
    mcp_server_url: str = Field(default="http://127.0.0.1:8000/mcp", min_length=1)

    # CORS origins for the Genie Next.js frontend (comma-separated).
    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        if not isinstance(value, str):
            return value
        trimmed = value.strip()
        if trimmed.startswith("postgres://"):
            return "postgresql+psycopg://" + trimmed[len("postgres://") :]
        if trimmed.startswith("postgresql://"):
            return "postgresql+psycopg://" + trimmed[len("postgresql://") :]
        return trimmed

    @field_validator("jwt_algorithm")
    @classmethod
    def validate_jwt_algorithm(cls, value: str) -> str:
        allowed = {"HS256", "HS384", "HS512"}
        if value not in allowed:
            raise ValueError(f"Unsupported JWT algorithm {value!r}; allowed: {sorted(allowed)}")
        return value

    @field_validator("app_timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unknown IANA timezone: {value!r}") from exc
        return value

    @field_validator("dataset_dir", mode="before")
    @classmethod
    def resolve_dataset_dir(cls, value: str | Path) -> Path:
        path = Path(value)
        if not path.is_absolute():
            return (REPO_ROOT / path).resolve()
        return path.resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
