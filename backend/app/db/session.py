"""SQLAlchemy 2.x engine, session factory, and connectivity check."""

from collections.abc import Generator
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def _build_engine_kwargs(database_url: str, connect_timeout_seconds: int) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if database_url.startswith("postgresql+psycopg://"):
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
        kwargs["connect_args"] = {"connect_timeout": connect_timeout_seconds}
    elif database_url.startswith("postgresql://"):
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10
        kwargs["connect_args"] = {"connect_timeout": connect_timeout_seconds}
    return kwargs


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Create and cache the SQLAlchemy engine from current settings."""
    settings = get_settings()
    kwargs = _build_engine_kwargs(
        settings.database_url,
        settings.db_connect_timeout_seconds,
    )
    return create_engine(settings.database_url, **kwargs)


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Create and cache the SQLAlchemy session factory."""
    return sessionmaker(
        bind=get_engine(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def clear_db_cache() -> None:
    """Dispose cached engine and reset factories (useful for tests)."""
    if get_engine.cache_info().currsize > 0:
        get_engine().dispose()
    get_session_factory.cache_clear()
    get_engine.cache_clear()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session per request."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_db_connection() -> bool:
    """Execute a lightweight SELECT 1 probe without leaking error details."""
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False
