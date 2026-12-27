"""Shopping cart CRUD, ownership isolation, and backend diet/allergen enforcement tests."""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_clock
from app.models import Dish, Restaurant

VALID_PASSWORD = "StrongPassword123!"


def _setup_catalog(session: Session) -> None:
    session.add_all(
        [
            Restaurant(
                id="R001",
                name="Open Kitchen",
                city="Bengaluru",
                cuisine="South Indian",
                description="Fresh meals.",
                lat=12.97,
                lng=77.59,
                rating=Decimal("4.5"),
                open_hours="10:00-23:00",
                is_open=True,
                price_band=2,
            ),
            Restaurant(
                id="R002",
                name="Second Kitchen",
                city="Bengaluru",
                cuisine="North Indian",
                description="North Indian.",
                lat=12.98,
                lng=77.60,
                rating=Decimal("4.4"),
                open_hours="10:00-23:00",
                is_open=True,
                price_band=2,
            ),
            Restaurant(
                id="R003",
                name="Closed Kitchen",
                city="Bengaluru",
                cuisine="Desserts",
                description="Closed.",
                lat=12.99,
                lng=77.61,
                rating=Decimal("4.0"),
                open_hours="10:00-23:00",
                is_open=False,
                price_band=1,
            ),
            Dish(
                id="D0001",
                restaurant_id="R001",
                name="Jain Idli",
                veg_type="veg",
                jain_friendly=True,
                spice_level=0,
                allergens=[],
                price=Decimal("100.00"),
                prep_minutes=10,
                rating=Decimal("4.6"),
            ),
            Dish(
                id="D0002",
                restaurant_id="R001",
                name="Peanut Dosa",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                allergens=["peanut"],
                price=Decimal("150.00"),
                prep_minutes=12,
                rating=Decimal("4.2"),
            ),
            Dish(
                id="D0003",
                restaurant_id="R001",
                name="Egg Curry",
                veg_type="egg",
                jain_friendly=False,
                spice_level=3,
                allergens=["egg"],
                price=Decimal("200.00"),
                prep_minutes=15,
                rating=Decimal("4.1"),
            ),
            Dish(
                id="D0004",
                restaurant_id="R001",
                name="Chicken Fry",
                veg_type="nonveg",
                jain_friendly=False,
                spice_level=4,
                allergens=[],
                price=Decimal("300.00"),
                prep_minutes=20,
                rating=Decimal("4.4"),
            ),
            Dish(
                id="D0005",
                restaurant_id="R002",
                name="Paneer Tikka",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                allergens=["dairy"],
                price=Decimal("250.00"),
                prep_minutes=18,
                rating=Decimal("4.5"),
            ),
            Dish(
                id="D0006",
                restaurant_id="R003",
                name="Closed Cake",
                veg_type="veg",
                jain_friendly=True,
                spice_level=0,
                allergens=["dairy"],
                price=Decimal("180.00"),
                prep_minutes=10,
                rating=Decimal("4.0"),
            ),
        ]
    )
    session.commit()


def _user_headers(
    client: TestClient,
    email: str,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
) -> dict[str, str]:
    resp = client.post(
        "/api/auth/signup",
        json={"email": email, "password": VALID_PASSWORD, "name": "Test"},
    )
    assert resp.status_code == 201
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    client.patch(
        "/api/users/me/profile",
        json={"diet": diet, "allergens": allergens or []},
        headers=headers,
    )
    return headers


def test_cart_crud_version_increments_and_restaurant_conflict(
    api_client: TestClient,
    db_session: Session,
) -> None:
    _setup_catalog(db_session)
    api_client.app.dependency_overrides[get_clock] = lambda: datetime(  # type: ignore[attr-defined]
        2026, 12, 22, 7, 0, tzinfo=UTC
    )
    headers = _user_headers(api_client, "cart@example.com", diet="veg")

    empty = api_client.get("/api/cart", headers=headers).json()
    assert empty["items"] == [] and empty["version"] == 1 and empty["restaurant"] is None

    # Add dish -> version 2
    added = api_client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 2},
        headers=headers,
    )
    assert added.status_code == 200
    body = added.json()
    assert body["version"] == 2
    assert Decimal(body["subtotal"]) == Decimal("200.00")
    assert body["restaurant"]["id"] == "R001"
    item_id = body["items"][0]["id"]

    # Repeated addition increments quantity -> version 3
    again = api_client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=headers,
    ).json()
    assert again["version"] == 3
    assert again["items"][0]["quantity"] == 3
    assert Decimal(again["subtotal"]) == Decimal("300.00")

    # Different restaurant returns 409 without silently clearing cart.
    conflict = api_client.post(
        "/api/cart/items",
        json={"dish_id": "D0005", "quantity": 1},
        headers=headers,
    )
    assert conflict.status_code == 409
    assert api_client.post(
        "/api/cart/restaurant",
        json={"restaurant_id": "R002"},
        headers=headers,
    ).status_code == 409
    assert api_client.get("/api/cart", headers=headers).json()["restaurant"]["id"] == "R001"

    # Update quantity -> version 4
    updated = api_client.patch(
        f"/api/cart/items/{item_id}",
        json={"quantity": 4},
        headers=headers,
    ).json()
    assert updated["version"] == 4
    assert Decimal(updated["subtotal"]) == Decimal("400.00")

    # Invalid quantity rejected
    assert (
        api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 0}, headers=headers).status_code
        == 422
    )

    # Clear cart -> resets restaurant & increments version -> 5
    cleared = api_client.delete("/api/cart", headers=headers).json()
    assert cleared["version"] == 5
    assert cleared["items"] == []
    assert cleared["restaurant"] is None

    # Now switching restaurant explicitly works -> version 6
    switched = api_client.post(
        "/api/cart/restaurant",
        json={"restaurant_id": "R002"},
        headers=headers,
    ).json()
    assert switched["version"] == 6
    assert switched["restaurant"]["id"] == "R002"


def test_cart_diet_allergen_closed_restaurant_and_ownership_rules(
    api_client: TestClient,
    db_session: Session,
) -> None:
    _setup_catalog(db_session)
    api_client.app.dependency_overrides[get_clock] = lambda: datetime(  # type: ignore[attr-defined]
        2026, 12, 22, 7, 0, tzinfo=UTC
    )

    veg_h = _user_headers(api_client, "veg@example.com", diet="veg", allergens=["peanut"])
    jain_h = _user_headers(api_client, "jain@example.com", diet="jain")
    egg_h = _user_headers(api_client, "egg@example.com", diet="eggetarian")
    nonveg_h = _user_headers(api_client, "nv@example.com", diet="nonveg")

    # Closed restaurant rejected (static flag).
    assert api_client.post("/api/cart/items", json={"dish_id": "D0006", "quantity": 1}, headers=veg_h).status_code == 400

    # Veg user rejects egg & nonveg & peanut allergen.
    assert api_client.post("/api/cart/items", json={"dish_id": "D0003", "quantity": 1}, headers=veg_h).status_code == 400
    assert api_client.post("/api/cart/items", json={"dish_id": "D0004", "quantity": 1}, headers=veg_h).status_code == 400
    peanut_resp = api_client.post("/api/cart/items", json={"dish_id": "D0002", "quantity": 1}, headers=veg_h)
    assert peanut_resp.status_code == 400
    assert "peanut" in peanut_resp.json()["detail"].lower()

    # Jain user accepts Jain dish, rejects non-Jain veg dish.
    assert api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=jain_h).status_code == 200
    assert api_client.post("/api/cart/items", json={"dish_id": "D0002", "quantity": 1}, headers=jain_h).status_code == 400

    # Eggetarian accepts egg, rejects nonveg.
    assert api_client.post("/api/cart/items", json={"dish_id": "D0003", "quantity": 1}, headers=egg_h).status_code == 200
    assert api_client.post("/api/cart/items", json={"dish_id": "D0004", "quantity": 1}, headers=egg_h).status_code == 400

    # Nonveg accepts nonveg.
    assert api_client.post("/api/cart/items", json={"dish_id": "D0004", "quantity": 1}, headers=nonveg_h).status_code == 200

    # Caller cannot inject trusted diet/allergens/user_id into cart request.
    assert (
        api_client.post(
            "/api/cart/items",
            json={"dish_id": "D0001", "quantity": 1, "diet": "nonveg"},
            headers=veg_h,
        ).status_code
        == 422
    )

    # Cross-user cart item mutation/delete returns 404.
    jain_item_id = api_client.get("/api/cart", headers=jain_h).json()["items"][0]["id"]
    assert (
        api_client.patch(
            f"/api/cart/items/{jain_item_id}",
            json={"quantity": 2},
            headers=veg_h,
        ).status_code
        == 404
    )
    assert api_client.delete(f"/api/cart/items/{jain_item_id}", headers=veg_h).status_code == 404

    # Deleting last item resets restaurant_id.
    rm = api_client.delete(f"/api/cart/items/{jain_item_id}", headers=jain_h).json()
    assert rm["items"] == [] and rm["restaurant"] is None

    # Outside open hours rejected.
    api_client.app.dependency_overrides[get_clock] = lambda: datetime(  # type: ignore[attr-defined]
        2026, 12, 22, 19, 0, tzinfo=UTC  # 00:30 IST next day (R001 closed)
    )
    assert api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=veg_h).status_code == 400
