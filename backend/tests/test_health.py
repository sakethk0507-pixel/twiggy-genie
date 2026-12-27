"""Health and database readiness endpoint tests."""

from fastapi.testclient import TestClient
import pytest

from app.main import create_app


def test_health_endpoint_when_db_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.routes.health.check_db_connection", lambda: True)
    client = TestClient(create_app())

    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"


def test_health_endpoint_when_db_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.routes.health.check_db_connection", lambda: False)
    client = TestClient(create_app())

    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "unavailable"


def test_health_db_endpoint_returns_200_when_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.routes.health.check_db_connection", lambda: True)
    client = TestClient(create_app())

    response = client.get("/health/db")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "connected"}


def test_health_db_endpoint_returns_503_when_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.routes.health.check_db_connection", lambda: False)
    client = TestClient(create_app())

    response = client.get("/health/db")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "unavailable"}
