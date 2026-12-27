"""User profile and delivery address ownership/constraint tests."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.models import Cart, OrderConfirmation, UserAddress

VALID_PASSWORD = "StrongPassword123!"


def _register_and_headers(client: TestClient, email: str, name: str = "User") -> tuple[str, dict]:
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": VALID_PASSWORD, "name": name},
    )
    assert resp.status_code == 201
    data = resp.json()
    return data["user"]["id"], {"Authorization": f"Bearer {data['access_token']}"}


def _create_address(client: TestClient, headers: dict, **overrides: object):
    payload = {
        "label": "Home",
        "address_line": "12 MG Road",
        "city": "Bengaluru",
        "postal_code": "560001",
        "lat": 12.9716,
        "lng": 77.5946,
        "is_default": False,
    }
    payload.update(overrides)
    return client.post("/api/users/me/addresses", json=payload, headers=headers)


def test_profile_get_partial_updates_and_clear_budget(api_client: TestClient) -> None:
    user_id, headers = _register_and_headers(api_client, "prof@example.com")

    me = api_client.get("/api/users/me", headers=headers)
    assert me.status_code == 200
    body = me.json()
    assert body["id"] == user_id
    assert "hashed_password" not in body
    assert body["profile"]["diet"] == "veg"
    assert body["profile"]["allergens"] == []

    # Update diet and allergens without touching city/budget.
    r1 = api_client.patch(
        "/api/users/me/profile",
        json={"diet": "eggetarian", "allergens": ["peanut", "shellfish"]},
        headers=headers,
    )
    assert r1.status_code == 200
    assert r1.json()["diet"] == "eggetarian"
    assert r1.json()["allergens"] == ["peanut", "shellfish"]
    assert r1.json()["city"] is None

    # Set city explicitly.
    r_city = api_client.patch(
        "/api/users/me/profile",
        json={"city": "Hyderabad"},
        headers=headers,
    )
    assert r_city.status_code == 200
    assert r_city.json()["city"] == "Hyderabad"
    assert r_city.json()["diet"] == "eggetarian"

    # Update budget only — preserves diet, allergens, and city.
    r2 = api_client.patch(
        "/api/users/me/profile",
        json={"default_budget": "450.50"},
        headers=headers,
    )
    assert r2.status_code == 200
    assert r2.json()["diet"] == "eggetarian"
    assert r2.json()["allergens"] == ["peanut", "shellfish"]
    assert r2.json()["city"] == "Hyderabad"
    assert Decimal(r2.json()["default_budget"]) == Decimal("450.50")

    # Empty allergen list preserved; explicit null clears budget and city.
    r3 = api_client.patch(
        "/api/users/me/profile",
        json={"allergens": [], "default_budget": None, "city": None},
        headers=headers,
    )
    assert r3.status_code == 200
    assert r3.json()["allergens"] == []
    assert r3.json()["default_budget"] is None
    assert r3.json()["city"] is None
    assert r3.json()["diet"] == "eggetarian"


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_profile_accepts_all_four_diets(api_client: TestClient, diet: str) -> None:
    _, headers = _register_and_headers(api_client, f"{diet}@example.com")
    resp = api_client.patch("/api/users/me/profile", json={"diet": diet}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["diet"] == diet


def test_profile_rejects_invalid_values_and_cross_user_isolation(api_client: TestClient) -> None:
    _, h_a = _register_and_headers(api_client, "a@example.com")
    _, h_b = _register_and_headers(api_client, "b@example.com")

    assert api_client.patch("/api/users/me/profile", json={"diet": "vegan"}, headers=h_a).status_code == 422
    assert (
        api_client.patch("/api/users/me/profile", json={"allergens": ["sesame"]}, headers=h_a).status_code
        == 422
    )
    assert (
        api_client.patch(
            "/api/users/me/profile",
            json={"allergens": ["peanut", "peanut"]},
            headers=h_a,
        ).status_code
        == 422
    )
    assert (
        api_client.patch("/api/users/me/profile", json={"default_budget": 0}, headers=h_a).status_code
        == 422
    )
    assert (
        api_client.patch("/api/users/me/profile", json={"default_budget": -50}, headers=h_a).status_code
        == 422
    )
    assert api_client.patch("/api/users/me/profile", json={"diet": None}, headers=h_a).status_code == 422

    # Caller-supplied user_id rejected.
    assert (
        api_client.patch(
            "/api/users/me/profile",
            json={"diet": "jain", "user_id": "00000000-0000-0000-0000-000000000000"},
            headers=h_a,
        ).status_code
        == 422
    )

    assert api_client.patch("/api/users/me/profile", json={"diet": "jain"}, headers=h_a).status_code == 200
    assert api_client.get("/api/users/me", headers=h_b).json()["profile"]["diet"] == "veg"


def test_address_crud_single_default_and_coordinate_validation(api_client: TestClient) -> None:
    _, headers = _register_and_headers(api_client, "addr@example.com")

    assert _create_address(api_client, headers, lat=95.0).status_code == 422
    assert _create_address(api_client, headers, lng=190.0).status_code == 422

    home = _create_address(api_client, headers, label="Home", is_default=True)
    assert home.status_code == 201
    home_id = home.json()["id"]

    office = _create_address(api_client, headers, label="Office", is_default=False)
    assert office.status_code == 201
    office_id = office.json()["id"]

    # Creating another address with is_default=True demotes the previous default.
    gym = _create_address(api_client, headers, label="Gym", is_default=True)
    assert gym.status_code == 201
    gym_id = gym.json()["id"]

    listed = api_client.get("/api/users/me/addresses", headers=headers).json()
    defaults = [a["id"] for a in listed if a["is_default"]]
    assert defaults == [gym_id]

    # Promote Office via /default endpoint.
    promoted = api_client.patch(f"/api/users/me/addresses/{office_id}/default", headers=headers)
    assert promoted.status_code == 200
    assert promoted.json()["is_default"] is True

    listed_after = api_client.get("/api/users/me/addresses", headers=headers).json()
    assert [a["id"] for a in listed_after if a["is_default"]] == [office_id]

    # Update address.
    updated = api_client.patch(
        f"/api/users/me/addresses/{home_id}",
        json={"label": "Parents Home"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["label"] == "Parents Home"

    # Delete address.
    deleted = api_client.delete(f"/api/users/me/addresses/{home_id}", headers=headers)
    assert deleted.status_code == 204
    assert len(api_client.get("/api/users/me/addresses", headers=headers).json()) == 2


def test_cross_user_address_access_returns_404(api_client: TestClient) -> None:
    _, h_a = _register_and_headers(api_client, "owner@example.com")
    _, h_b = _register_and_headers(api_client, "other@example.com")

    addr_a = _create_address(api_client, h_a, label="Secret Home", is_default=True).json()["id"]

    assert api_client.get("/api/users/me/addresses", headers=h_b).json() == []
    assert (
        api_client.patch(
            f"/api/users/me/addresses/{addr_a}",
            json={"label": "Hijacked"},
            headers=h_b,
        ).status_code
        == 404
    )
    assert api_client.delete(f"/api/users/me/addresses/{addr_a}", headers=h_b).status_code == 404
    assert (
        api_client.patch(f"/api/users/me/addresses/{addr_a}/default", headers=h_b).status_code
        == 404
    )


def test_delete_referenced_address_returns_409(
    api_client: TestClient,
    db_session: Session,
) -> None:
    user_id, headers = _register_and_headers(api_client, "ref@example.com")
    addr_id = _create_address(api_client, headers, is_default=True).json()["id"]

    cart = db_session.query(Cart).filter_by(user_id=UUID(user_id)).one()
    db_session.add(
        OrderConfirmation(
            user_id=UUID(user_id),
            cart_id=cart.id,
            address_id=UUID(addr_id),
            cart_version=1,
            cart_snapshot={"items": []},
            cart_snapshot_hash="b" * 64,
            quoted_total=Decimal("100.00"),
            expires_at=datetime.now(UTC) + timedelta(minutes=5),
        )
    )
    db_session.commit()

    resp = api_client.delete(f"/api/users/me/addresses/{addr_id}", headers=headers)
    assert resp.status_code == 409
    assert db_session.get(UserAddress, UUID(addr_id)) is not None
