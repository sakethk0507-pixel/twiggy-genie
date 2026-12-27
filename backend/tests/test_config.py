"""Configuration and environment-variable loading tests."""

from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import REPO_ROOT, Settings, get_settings


def test_default_dataset_dir_points_to_existing_source_folder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:pass@localhost:5432/twiggy")
    monkeypatch.delenv("DATASET_DIR", raising=False)

    settings = Settings(_env_file=None)
    assert settings.dataset_dir == (REPO_ROOT / "twiggy_genie_v1").resolve()
    assert (settings.dataset_dir / "restaurants.json").is_file()
    assert (settings.dataset_dir / "dishes.json").is_file()
    assert (settings.dataset_dir / "intents.json").is_file()


def test_relative_dataset_dir_resolves_against_repo_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:pass@localhost:5432/twiggy")
    monkeypatch.setenv("DATASET_DIR", "./twiggy_genie_v1")

    settings = Settings(_env_file=None)
    assert settings.dataset_dir == (REPO_ROOT / "twiggy_genie_v1").resolve()


def test_policy_defaults_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:pass@localhost:5432/twiggy")

    settings = get_settings()
    assert settings.app_timezone == "Asia/Kolkata"
    assert settings.high_value_reconfirm_threshold == Decimal("2000.00")
    assert settings.avg_delivery_speed_kmh == 25.0
    assert settings.order_confirmation_ttl_seconds == 300


def test_missing_database_url_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_invalid_timezone_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("APP_TIMEZONE", "Mars/Olympus_Mons")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_env_example_contains_required_keys() -> None:
    env_example = REPO_ROOT / ".env.example"
    assert env_example.is_file()
    content = env_example.read_text(encoding="utf-8")
    for key in (
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "DATABASE_URL",
        "DATASET_DIR",
        "APP_TIMEZONE",
        "HIGH_VALUE_RECONFIRM_THRESHOLD",
        "AVG_DELIVERY_SPEED_KMH",
        "JWT_SECRET_KEY",
        "JWT_ALGORITHM",
        "JWT_ISSUER",
        "JWT_AUDIENCE",
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES",
        "ARGON2_TIME_COST",
        "ARGON2_MEMORY_COST_KIB",
        "ARGON2_PARALLELISM",
        "ENABLE_EVAL_TOKEN_ENDPOINT",
    ):
        assert f"{key}=" in content


def test_missing_jwt_secret_key_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_unsafe_jwt_algorithm_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("JWT_ALGORITHM", "none")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_absolute_dataset_dir_is_preserved(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    monkeypatch.setenv("DATASET_DIR", str(tmp_path))

    settings = Settings(_env_file=None)
    assert settings.dataset_dir == tmp_path.resolve()


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        (
            "postgres://user:pass@host.example:5432/twiggy",
            "postgresql+psycopg://user:pass@host.example:5432/twiggy",
        ),
        (
            "postgresql://user:pass@host.example:5432/twiggy?sslmode=require",
            "postgresql+psycopg://user:pass@host.example:5432/twiggy?sslmode=require",
        ),
        (
            "postgresql+psycopg://user:pass@host.example:5432/twiggy",
            "postgresql+psycopg://user:pass@host.example:5432/twiggy",
        ),
        ("sqlite:///:memory:", "sqlite:///:memory:"),
    ],
)
def test_database_url_normalizes_for_psycopg(
    monkeypatch: pytest.MonkeyPatch,
    raw_url: str,
    expected: str,
) -> None:
    monkeypatch.setenv("DATABASE_URL", raw_url)
    settings = Settings(_env_file=None)
    assert settings.database_url == expected
