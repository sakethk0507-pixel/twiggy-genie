"""Shared pytest fixtures for Phase 1 offline schema and API tests."""

from collections.abc import Generator
import os
import secrets

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

# Ensure Settings can load cleanly during test collection without a real .env file.
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("JWT_SECRET_KEY", secrets.token_urlsafe(48))
os.environ.setdefault("ENABLE_EVAL_TOKEN_ENDPOINT", "true")
os.environ.setdefault("ENABLE_ORDER_SIMULATOR", "true")

from app import models as _models  # noqa: E402, F401
from app.core.config import get_settings  # noqa: E402
from app.core.security import clear_security_cache  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import clear_db_cache, get_db  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture(autouse=True)
def reset_settings_and_db_cache() -> Generator[None, None, None]:
    """Keep settings, security, and engine caches isolated between tests."""
    get_settings.cache_clear()
    clear_security_cache()
    clear_db_cache()
    yield
    get_settings.cache_clear()
    clear_security_cache()
    clear_db_cache()


@pytest.fixture()
def sqlite_engine() -> Generator[Engine, None, None]:
    """In-memory SQLite engine with foreign key enforcement enabled."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def db_session(sqlite_engine: Engine) -> Generator[Session, None, None]:
    """Transactional SQLAlchemy session bound to the offline SQLite test DB."""
    factory = sessionmaker(bind=sqlite_engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def api_client(sqlite_engine: Engine) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to the isolated in-memory SQLite DB."""
    factory = sessionmaker(bind=sqlite_engine, autoflush=False, expire_on_commit=False)
    application = create_app()

    def _override_get_db() -> Generator[Session, None, None]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = _override_get_db
    with TestClient(application) as client:
        yield client
    application.dependency_overrides.clear()
