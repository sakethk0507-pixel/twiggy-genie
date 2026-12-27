"""Order preview, high-value confirmation, atomic placement, tracking, and lifecycle tests."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.api.deps import get_clock
from app.core.config import get_settings
from app.models import Dish, Order, OrderConfirmation, Restaurant

VALID_PASSWORD = "StrongPassword123!"
OPEN_UTC = datetime(2026, 12, 22, 7, 0, tzinfo=UTC)  # 12:30 IST


def _seed_orders_catalog(session: Session) -> None:
    session.add_all(
        [
            Restaurant(
                id="R001",
                name="Spice Bistro",
                city="Bengaluru",
                cuisine="South Indian",
                description="Tasty food.",
                lat=12.9716,
                lng=77.5946,
                rating=Decimal("4.6"),
                open_hours="10:00-23:00",
                is_open=True,
                price_band=2,
            ),
            # Exact ₹2,000.00 test dish:
            # subtotal = 1866.67? Wait: with delivery_fee=40.00 and tax=5%:
            # If subtotal = 1000.00 -> tax=50.00, fee=40.00, total=1090.00
            # With delivery_fee=0 in test monkeypatch OR subtotal=1860? 1860*1.05+40 = 1993.00.
            # So we'll set delivery_fee=40.00 and tax_rate=0.05 via exact price when needed.
            Dish(
                id="D0001",
                restaurant_id="R001",
                name="Masala Dosa",
                veg_type="veg",
                jain_friendly=True,
                spice_level=1,
                allergens=[],
                price=Decimal("200.00"),
                prep_minutes=15,
                rating=Decimal("4.5"),
            ),
            Dish(
                id="D0002",
                restaurant_id="R001",
                name="Family Feast",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                allergens=["peanut"],
                price=Decimal("1000.00"),
                prep_minutes=20,
                rating=Decimal("4.4"),
            ),
            Dish(
                id="D0003",
                restaurant_id="R001",
                name="Exact2000Bundle",
                veg_type="veg",
                jain_friendly=True,
                spice_level=0,
                allergens=[],
                price=Decimal("1960.00"),
                prep_minutes=12,
                rating=Decimal("4.8"),
            ),
        ]
    )
    session.commit()


def _create_user_and_address(
    client: TestClient,
    email: str,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    with_address: bool = True,
) -> tuple[dict[str, str], str | None]:
    signup = client.post(
        "/api/auth/signup",
        json={"email": email, "password": VALID_PASSWORD, "name": "Order User"},
    )
    assert signup.status_code == 201
    headers = {"Authorization": f"Bearer {signup.json()['access_token']}"}
    client.patch(
        "/api/users/me/profile",
        json={"diet": diet, "allergens": allergens or []},
        headers=headers,
    )
    if not with_address:
        return headers, None
    addr = client.post(
        "/api/users/me/addresses",
        json={
            "label": "Home",
            "address_line": "1 MG Road",
            "city": "Bengaluru",
            "lat": 12.9916,
            "lng": 77.6146,
            "is_default": True,
        },
        headers=headers,
    )
    assert addr.status_code == 201
    return headers, addr.json()["id"]


def test_preview_happy_path_eta_and_missing_or_foreign_address(
    api_client: TestClient,
    db_session: Session,
) -> None:
    _seed_orders_catalog(db_session)
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC  # type: ignore[attr-defined]
    h_a, addr_a = _create_user_and_address(api_client, "oa@example.com")
    h_b, addr_b = _create_user_and_address(api_client, "ob@example.com")
    h_no_addr, _ = _create_user_and_address(api_client, "noaddr@example.com", with_address=False)

    # Empty cart rejected.
    assert api_client.post("/api/orders/preview", json={}, headers=h_a).status_code == 400

    api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 2}, headers=h_a)
    # Missing address & no default.
    api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h_no_addr)
    assert api_client.post("/api/orders/preview", json={}, headers=h_no_addr).status_code == 400

    # Foreign address rejected with 404.
    assert api_client.post("/api/orders/preview", json={"address_id": addr_b}, headers=h_a).status_code == 404

    # Valid preview using default address: subtotal=400, fee=40, tax=20, total=460.
    preview = api_client.post("/api/orders/preview", json={}, headers=h_a)
    assert preview.status_code == 200
    body = preview.json()
    assert body["confirmation_id"] is not None
    assert body["requires_high_value_confirmation"] is False
    assert Decimal(body["subtotal"]) == Decimal("400.00")
    assert Decimal(body["delivery_fee"]) == Decimal("40.00")
    assert Decimal(body["tax"]) == Decimal("20.00")
    assert Decimal(body["total_amount"]) == Decimal("460.00")
    assert body["estimated_eta_minutes"] > 15
    assert "Haversine" in body["eta_note"]
    assert body["delivery_address"]["id"] == addr_a

    # Other user cannot place using User A's confirmation ID.
    api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h_b)
    foreign_place = api_client.post(
        "/api/orders/place",
        json={"confirmation_id": body["confirmation_id"]},
        headers=h_b,
    )
    assert foreign_place.status_code == 404


def test_high_value_threshold_boundaries_and_two_step_challenge(
    api_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_orders_catalog(db_session)
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC  # type: ignore[attr-defined]
    # Zero tax for clean Decimal boundary checks: delivery_fee=40.00.
    monkeypatch.setenv("TAX_RATE", "0")
    get_settings.cache_clear()

    h_a, addr_a = _create_user_and_address(api_client, "hv-a@example.com")
    h_b, _ = _create_user_and_address(api_client, "hv-b@example.com")
    dish3 = db_session.get(Dish, "D0003")
    assert dish3 is not None

    # 1. ₹1,999.99 (1959.99 + 40.00): NO additional confirmation required.
    dish3.price = Decimal("1959.99")
    db_session.commit()
    api_client.post("/api/cart/items", json={"dish_id": "D0003", "quantity": 1}, headers=h_a)
    below = api_client.post("/api/orders/preview", json={}, headers=h_a).json()
    assert Decimal(below["total_amount"]) == Decimal("1999.99")
    assert below["requires_high_value_confirmation"] is False
    assert below["confirmation_id"] is not None
    assert below["high_value_challenge_id"] is None

    # 2. Exactly ₹2,000.00 (1960.00 + 40.00): NO additional confirmation required.
    dish3.price = Decimal("1960.00")
    db_session.commit()
    exact = api_client.post("/api/orders/preview", json={}, headers=h_a).json()
    assert Decimal(exact["total_amount"]) == Decimal("2000.00")
    assert exact["requires_high_value_confirmation"] is False
    assert exact["confirmation_id"] is not None
    assert exact["high_value_challenge_id"] is None

    # 3. ₹2,000.01 (1960.01 + 40.00): server-enforced two-step confirmation required.
    dish3.price = Decimal("1960.01")
    db_session.commit()

    # Single-call bypass rejected!
    bypass_first = api_client.post(
        "/api/orders/preview",
        json={"confirm_high_value": True},
        headers=h_a,
    )
    assert bypass_first.status_code == 409

    # Step 1 returns non-orderable high_value_challenge_id, confirmation_id=None.
    step1 = api_client.post("/api/orders/preview", json={"confirm_high_value": False}, headers=h_a)
    assert step1.status_code == 200
    s1 = step1.json()
    assert Decimal(s1["total_amount"]) == Decimal("2000.01")
    assert s1["requires_high_value_confirmation"] is True
    assert s1["high_value_confirmed"] is False
    assert s1["confirmation_id"] is None
    challenge_id = s1["high_value_challenge_id"]
    assert challenge_id is not None

    # Challenge ID without confirm_high_value=true rejected.
    assert (
        api_client.post(
            "/api/orders/preview",
            json={"confirm_high_value": False, "high_value_challenge_id": challenge_id},
            headers=h_a,
        ).status_code
        == 400
    )

    # Pending challenge cannot place an order!
    assert (
        api_client.post("/api/orders/place", json={"confirmation_id": challenge_id}, headers=h_a).status_code
        == 409
    )

    # Foreign user cannot confirm User A's challenge.
    api_client.post("/api/cart/items", json={"dish_id": "D0003", "quantity": 1}, headers=h_b)
    assert (
        api_client.post(
            "/api/orders/preview",
            json={"confirm_high_value": True, "high_value_challenge_id": challenge_id},
            headers=h_b,
        ).status_code
        == 404
    )

    # Expired challenge fails.
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC + timedelta(seconds=301)  # type: ignore[attr-defined]
    assert (
        api_client.post(
            "/api/orders/preview",
            json={"confirm_high_value": True, "high_value_challenge_id": challenge_id},
            headers=h_a,
        ).status_code
        == 409
    )
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC  # type: ignore[attr-defined]

    # Changed dish price invalidates challenge.
    dish3.price = Decimal("1970.00")
    db_session.commit()
    assert (
        api_client.post(
            "/api/orders/preview",
            json={"confirm_high_value": True, "high_value_challenge_id": challenge_id},
            headers=h_a,
        ).status_code
        == 409
    )
    dish3.price = Decimal("1960.01")
    db_session.commit()

    # Changed delivery fee / tax invalidates challenge.
    monkeypatch.setenv("TAX_RATE", "0.05")
    get_settings.cache_clear()
    assert (
        api_client.post(
            "/api/orders/preview",
            json={"confirm_high_value": True, "high_value_challenge_id": challenge_id},
            headers=h_a,
        ).status_code
        == 409
    )
    monkeypatch.setenv("TAX_RATE", "0")
    get_settings.cache_clear()

    # Changed address invalidates challenge.
    api_client.patch(
        f"/api/users/me/addresses/{addr_a}",
        json={"address_line": "99 Edited Lane"},
        headers=h_a,
    )
    assert (
        api_client.post(
            "/api/orders/preview",
            json={"confirm_high_value": True, "high_value_challenge_id": challenge_id},
            headers=h_a,
        ).status_code
        == 409
    )

    # Fresh Step 1 -> changed cart invalidates challenge.
    c_cart = api_client.post("/api/orders/preview", json={}, headers=h_a).json()["high_value_challenge_id"]
    api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h_a)
    assert (
        api_client.post(
            "/api/orders/preview",
            json={"confirm_high_value": True, "high_value_challenge_id": c_cart},
            headers=h_a,
        ).status_code
        == 409
    )

    # Valid Step 1 -> Step 2 -> single-use placement -> replay rejected.
    c_valid = api_client.post("/api/orders/preview", json={}, headers=h_a).json()["high_value_challenge_id"]
    step2 = api_client.post(
        "/api/orders/preview",
        json={"confirm_high_value": True, "high_value_challenge_id": c_valid},
        headers=h_a,
    )
    assert step2.status_code == 200
    s2 = step2.json()
    assert s2["requires_high_value_confirmation"] is True
    assert s2["high_value_confirmed"] is True
    assert s2["high_value_challenge_id"] is None
    conf_id = s2["confirmation_id"]
    assert conf_id is not None

    # Replaying already-confirmed challenge ID fails.
    assert (
        api_client.post(
            "/api/orders/preview",
            json={"confirm_high_value": True, "high_value_challenge_id": c_valid},
            headers=h_a,
        ).status_code
        == 409
    )

    # Placement succeeds once, reuse fails.
    assert api_client.post("/api/orders/place", json={"confirmation_id": conf_id}, headers=h_a).status_code == 201
    assert api_client.post("/api/orders/place", json={"confirmation_id": conf_id}, headers=h_a).status_code == 409


def test_address_edit_between_preview_and_place_invalidates_confirmation(
    api_client: TestClient,
    db_session: Session,
) -> None:
    _seed_orders_catalog(db_session)
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC  # type: ignore[attr-defined]
    headers, addr_id = _create_user_and_address(api_client, "addredit@example.com")
    api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)

    # 1. Editing address_line invalidates confirmation.
    cid1 = api_client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    api_client.patch(
        f"/api/users/me/addresses/{addr_id}",
        json={"address_line": "42 Hijacked Road"},
        headers=headers,
    )
    r1 = api_client.post("/api/orders/place", json={"confirmation_id": cid1}, headers=headers)
    assert r1.status_code == 409
    assert db_session.query(Order).count() == 0
    assert len(api_client.get("/api/cart", headers=headers).json()["items"]) == 1

    # 2. Editing lat/lng invalidates confirmation.
    cid2 = api_client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    api_client.patch(
        f"/api/users/me/addresses/{addr_id}",
        json={"lat": 13.05, "lng": 77.70},
        headers=headers,
    )
    r2 = api_client.post("/api/orders/place", json={"confirmation_id": cid2}, headers=headers)
    assert r2.status_code == 409
    assert db_session.query(Order).count() == 0
    assert len(api_client.get("/api/cart", headers=headers).json()["items"]) == 1

    # 3. Unchanged address allows placement with exact confirmed snapshot.
    cid3 = api_client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    placed = api_client.post("/api/orders/place", json={"confirmation_id": cid3}, headers=headers)
    assert placed.status_code == 201
    snap = placed.json()["delivery_address_snapshot"]
    assert snap["address_line"] == "42 Hijacked Road"
    assert snap["lat"] == 13.05 and snap["lng"] == 77.70


def test_sub_microdegree_coordinate_edit_invalidates_confirmation(
    api_client: TestClient,
    db_session: Session,
) -> None:
    _seed_orders_catalog(db_session)
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC  # type: ignore[attr-defined]
    headers, addr_id = _create_user_and_address(api_client, "microcoord@example.com")
    api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)

    # 1. Sub-0.000001 latitude change invalidates confirmation (previously rounded by .6f).
    cid_lat = api_client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    api_client.patch(
        f"/api/users/me/addresses/{addr_id}",
        json={"lat": 12.9916 + 0.0000004},
        headers=headers,
    )
    r_lat = api_client.post("/api/orders/place", json={"confirmation_id": cid_lat}, headers=headers)
    assert r_lat.status_code == 409
    assert db_session.query(Order).count() == 0
    assert len(api_client.get("/api/cart", headers=headers).json()["items"]) == 1

    # 2. Sub-0.000001 longitude change invalidates confirmation.
    cid_lng = api_client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    api_client.patch(
        f"/api/users/me/addresses/{addr_id}",
        json={"lng": 77.6146 + 0.0000004},
        headers=headers,
    )
    r_lng = api_client.post("/api/orders/place", json={"confirmation_id": cid_lng}, headers=headers)
    assert r_lng.status_code == 409
    assert db_session.query(Order).count() == 0
    assert len(api_client.get("/api/cart", headers=headers).json()["items"]) == 1

    # 3. Unchanged address still succeeds and stores exact double-precision coordinates.
    cid_ok = api_client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    placed = api_client.post("/api/orders/place", json={"confirmation_id": cid_ok}, headers=headers)
    assert placed.status_code == 201
    snap = placed.json()["delivery_address_snapshot"]
    assert snap["lat"] == 12.9916 + 0.0000004
    assert snap["lng"] == 77.6146 + 0.0000004


def test_place_order_guards_and_cart_preservation_on_failure(
    api_client: TestClient,
    db_session: Session,
) -> None:
    _seed_orders_catalog(db_session)
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC  # type: ignore[attr-defined]
    headers, _ = _create_user_and_address(api_client, "guards@example.com")

    api_client.post("/api/cart/items", json={"dish_id": "D0002", "quantity": 1}, headers=headers)
    preview = api_client.post("/api/orders/preview", json={}, headers=headers).json()
    cid = preview["confirmation_id"]

    # 1. Expired confirmation rejected, cart preserved.
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC + timedelta(seconds=301)  # type: ignore[attr-defined]
    assert api_client.post("/api/orders/place", json={"confirmation_id": cid}, headers=headers).status_code == 409
    assert len(api_client.get("/api/cart", headers=headers).json()["items"]) == 1
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC  # type: ignore[attr-defined]

    # 2. User changes allergen profile to exclude peanut -> place rejected.
    api_client.patch("/api/users/me/profile", json={"allergens": ["peanut"]}, headers=headers)
    assert api_client.post("/api/orders/place", json={"confirmation_id": cid}, headers=headers).status_code == 400
    assert api_client.post("/api/orders/preview", json={}, headers=headers).status_code == 400
    api_client.patch("/api/users/me/profile", json={"allergens": []}, headers=headers)

    # 3. Dish price changes after preview -> snapshot hash mismatch (409).
    dish = db_session.get(Dish, "D0002")
    assert dish is not None
    dish.price = Decimal("1200.00")
    db_session.commit()
    assert api_client.post("/api/orders/place", json={"confirmation_id": cid}, headers=headers).status_code == 409
    dish.price = Decimal("1000.00")
    db_session.commit()

    # 4. Cart mutation after preview -> cart version mismatch (409).
    api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    assert api_client.post("/api/orders/place", json={"confirmation_id": cid}, headers=headers).status_code == 409

    # 5. Restaurant closes after preview -> placement rejected (400).
    fresh_cid = api_client.post("/api/orders/preview", json={}, headers=headers).json()["confirmation_id"]
    rest = db_session.get(Restaurant, "R001")
    assert rest is not None
    rest.is_open = False
    db_session.commit()
    assert api_client.post("/api/orders/place", json={"confirmation_id": fresh_cid}, headers=headers).status_code == 400
    rest.is_open = True
    db_session.commit()

    # 6. Successful placement clears cart, increments version, prevents reuse.
    placed = api_client.post("/api/orders/place", json={"confirmation_id": fresh_cid}, headers=headers)
    assert placed.status_code == 201
    order = placed.json()
    assert order["status"] == "PLACED"
    assert "cart_snapshot_hash" not in order
    assert "confirmation_id" not in order
    assert api_client.get("/api/cart", headers=headers).json()["items"] == []

    # Reusing same confirmation fails with 409.
    assert api_client.post("/api/orders/place", json={"confirmation_id": fresh_cid}, headers=headers).status_code == 409


def test_order_lifecycle_cancellation_tracking_and_isolation(
    api_client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_orders_catalog(db_session)
    api_client.app.dependency_overrides[get_clock] = lambda: OPEN_UTC  # type: ignore[attr-defined]
    h_a, _ = _create_user_and_address(api_client, "life-a@example.com")
    h_b, _ = _create_user_and_address(api_client, "life-b@example.com")

    def _place_one() -> str:
        api_client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h_a)
        cid = api_client.post("/api/orders/preview", json={}, headers=h_a).json()["confirmation_id"]
        resp = api_client.post("/api/orders/place", json={"confirmation_id": cid}, headers=h_a)
        assert resp.status_code == 201
        return resp.json()["id"]

    # Full forward progression: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED.
    oid1 = _place_one()
    for expected in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
        adv = api_client.post(f"/api/orders/{oid1}/advance", headers=h_a)
        assert adv.status_code == 200
        assert adv.json()["status"] == expected
        if expected == "PREPARING":
            # Cancellation rejected from PREPARING onwards.
            assert api_client.post(f"/api/orders/{oid1}/cancel", headers=h_a).status_code == 409

    # Terminal DELIVERED rejects further advance and cancel.
    assert api_client.post(f"/api/orders/{oid1}/advance", headers=h_a).status_code == 409
    assert api_client.post(f"/api/orders/{oid1}/cancel", headers=h_a).status_code == 409

    # Cross-user order access returns 404.
    assert api_client.get(f"/api/orders/{oid1}", headers=h_b).status_code == 404
    assert api_client.get(f"/api/orders/{oid1}/track", headers=h_b).status_code == 404
    assert api_client.post(f"/api/orders/{oid1}/cancel", headers=h_b).status_code == 404
    assert api_client.get("/api/orders", headers=h_b).json() == []

    # Cancel allowed from PLACED and ACCEPTED.
    oid2 = _place_one()
    trk = api_client.get(f"/api/orders/{oid2}/track", headers=h_a).json()
    assert trk["can_cancel"] is True and trk["next_status"] == "ACCEPTED"
    c2 = api_client.post(f"/api/orders/{oid2}/cancel", json={"reason": "changed mind"}, headers=h_a)
    assert c2.status_code == 200 and c2.json()["status"] == "CANCELLED"
    assert c2.json()["cancel_reason"] == "changed mind"
    assert api_client.post(f"/api/orders/{oid2}/advance", headers=h_a).status_code == 409

    oid3 = _place_one()
    assert api_client.post(f"/api/orders/{oid3}/advance", headers=h_a).json()["status"] == "ACCEPTED"
    assert api_client.post(f"/api/orders/{oid3}/cancel", headers=h_a).json()["status"] == "CANCELLED"

    # Simulator disabled in production AND when flag is false in development.
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    assert api_client.post(f"/api/orders/{oid1}/advance", headers=h_a).status_code == 403

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("ENABLE_ORDER_SIMULATOR", "false")
    get_settings.cache_clear()
    assert api_client.post(f"/api/orders/{oid1}/advance", headers=h_a).status_code == 403
