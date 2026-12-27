"""Evaluation token endpoint tests."""

from decimal import Decimal
from uuid import UUID

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Cart, User, UserProfile


def test_eval_token_creates_fresh_user_with_profile_and_cart(
    api_client: TestClient,
    db_session: Session,
) -> None:
    payload = {
        "profile": {
            "diet": "veg",
            "allergens": ["peanut", "shellfish"],
            "city": "Bengaluru",
            "budget": 500,
        }
    }
    r1 = api_client.post("/api/eval/token", json=payload)
    r2 = api_client.post("/api/eval/token", json=payload)
    assert r1.status_code == 200
    assert r2.status_code == 200

    tok1 = r1.json()["token"]
    tok2 = r2.json()["token"]
    assert tok1 != tok2
    assert "password" not in r1.json()
    assert "hashed_password" not in r1.json()

    me1 = api_client.get("/api/users/me", headers={"Authorization": f"Bearer {tok1}"})
    me2 = api_client.get("/api/users/me", headers={"Authorization": f"Bearer {tok2}"})
    assert me1.status_code == 200
    assert me2.status_code == 200
    assert me1.json()["id"] != me2.json()["id"]

    profile = me1.json()["profile"]
    assert profile["diet"] == "veg"
    assert profile["allergens"] == ["peanut", "shellfish"]
    assert profile["city"] == "Bengaluru"
    assert Decimal(profile["default_budget"]) == Decimal("500.00")

    uid = UUID(me1.json()["id"])
    assert db_session.get(User, uid) is not None
    assert db_session.query(UserProfile).filter_by(user_id=uid).one().city == "Bengaluru"
    assert db_session.query(Cart).filter_by(user_id=uid).one().version == 1


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_supports_all_four_diets(api_client: TestClient, diet: str) -> None:
    resp = api_client.post(
        "/api/eval/token",
        json={"profile": {"diet": diet, "allergens": [], "city": "Pune"}},
    )
    assert resp.status_code == 200
    me = api_client.get(
        "/api/users/me",
        headers={"Authorization": f"Bearer {resp.json()['token']}"},
    )
    assert me.status_code == 200
    assert me.json()["profile"]["diet"] == diet


def test_eval_token_rejects_invalid_profile_and_user_id(api_client: TestClient) -> None:
    bad_diet = api_client.post(
        "/api/eval/token",
        json={"profile": {"diet": "paleo", "allergens": [], "city": "Pune"}},
    )
    assert bad_diet.status_code == 422

    bad_allergen = api_client.post(
        "/api/eval/token",
        json={"profile": {"diet": "veg", "allergens": ["mustard"], "city": "Pune"}},
    )
    assert bad_allergen.status_code == 422

    bad_budget = api_client.post(
        "/api/eval/token",
        json={"profile": {"diet": "jain", "allergens": [], "city": "Delhi", "budget": -10}},
    )
    assert bad_budget.status_code == 422

    missing_city = api_client.post(
        "/api/eval/token",
        json={"profile": {"diet": "veg", "allergens": []}},
    )
    assert missing_city.status_code == 422

    null_city = api_client.post(
        "/api/eval/token",
        json={"profile": {"diet": "veg", "allergens": [], "city": None}},
    )
    assert null_city.status_code == 422

    injected_user_id = api_client.post(
        "/api/eval/token",
        json={
            "user_id": "00000000-0000-0000-0000-000000000000",
            "profile": {"diet": "veg", "allergens": [], "city": "Mumbai"},
        },
    )
    assert injected_user_id.status_code == 422


def test_eval_token_disabled_in_production_and_when_flag_false(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {"profile": {"diet": "eggetarian", "allergens": [], "city": "Chennai"}}

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ENABLE_EVAL_TOKEN_ENDPOINT", "true")
    get_settings.cache_clear()
    prod_resp = api_client.post("/api/eval/token", json=payload)
    assert prod_resp.status_code == 403

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ENABLE_EVAL_TOKEN_ENDPOINT", "false")
    get_settings.cache_clear()
    disabled_resp = api_client.post("/api/eval/token", json=payload)
    assert disabled_resp.status_code == 403
