"""Authentication tests: signup, login, Argon2id hashing, and JWT validation."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import jwt
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import authenticate_bearer_token
from app.core.config import get_settings
from app.core.exceptions import EmailAlreadyExistsError, InvalidAccessTokenError
from app.core.security import create_access_token
from app.models import Cart, User, UserProfile
from app.schemas.auth import SignupRequest
from app.services.auth_service import signup_user

VALID_PASSWORD = "StrongPassword123!"


def _signup(
    client: TestClient,
    *,
    email: str = "alice@example.com",
    password: str = VALID_PASSWORD,
    name: str = "Alice",
):
    return client.post(
        "/api/auth/signup",
        json={"email": email, "password": password, "name": name},
    )


def test_signup_creates_user_profile_and_cart_with_argon2id_hash(
    api_client: TestClient,
    db_session: Session,
) -> None:
    response = _signup(api_client, email="Alice@Example.com", name="Alice Doe")
    assert response.status_code == 201

    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"]
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["name"] == "Alice Doe"
    assert "password" not in body["user"]
    assert "hashed_password" not in body["user"]

    user = db_session.scalar(select(User).where(User.email == "alice@example.com"))
    assert user is not None
    assert user.hashed_password != VALID_PASSWORD
    assert user.hashed_password.startswith("$argon2id$")

    profile = db_session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    cart = db_session.scalar(select(Cart).where(Cart.user_id == user.id))
    assert (
        profile is not None
        and profile.diet == "veg"
        and profile.allergens == []
        and profile.city is None
    )
    assert cart is not None and cart.version == 1

    me_resp = api_client.get(
        "/api/users/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["profile"]["city"] is None


def test_signup_with_explicit_city_persists_city(
    api_client: TestClient,
    db_session: Session,
) -> None:
    resp = api_client.post(
        "/api/auth/signup",
        json={
            "email": "pune-user@example.com",
            "password": VALID_PASSWORD,
            "name": "Pune User",
            "city": "  Pune  ",
        },
    )
    assert resp.status_code == 201
    user = db_session.scalar(select(User).where(User.email == "pune-user@example.com"))
    assert user is not None
    profile = db_session.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    assert profile is not None and profile.city == "Pune"


def test_signup_rejects_duplicate_email(api_client: TestClient) -> None:
    assert _signup(api_client).status_code == 201
    dup = _signup(api_client, email="ALICE@example.com")
    assert dup.status_code == 409
    assert "already exists" in dup.json()["detail"].lower()


def test_signup_rejects_weak_password_and_extra_user_id(api_client: TestClient) -> None:
    weak = _signup(api_client, password="weak")
    assert weak.status_code == 422

    injected = api_client.post(
        "/api/auth/signup",
        json={
            "email": "bob@example.com",
            "password": VALID_PASSWORD,
            "name": "Bob",
            "user_id": str(uuid4()),
        },
    )
    assert injected.status_code == 422


def test_signup_rollback_leaves_no_partial_user(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_add_all = db_session.add_all

    def _boom(_items) -> None:
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(db_session, "add_all", _boom)
    with pytest.raises(RuntimeError, match="simulated failure"):
        signup_user(
            db_session,
            SignupRequest(email="rollback@example.com", password=VALID_PASSWORD, name="R"),
        )
    monkeypatch.setattr(db_session, "add_all", real_add_all)

    assert db_session.scalar(select(func.count()).select_from(User)) == 0
    assert db_session.scalar(select(func.count()).select_from(UserProfile)) == 0
    assert db_session.scalar(select(func.count()).select_from(Cart)) == 0


def test_login_success_and_consistent_invalid_credentials_error(api_client: TestClient) -> None:
    assert _signup(api_client).status_code == 201

    ok = api_client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": VALID_PASSWORD},
    )
    assert ok.status_code == 200
    assert ok.json()["token_type"] == "bearer"
    assert ok.json()["access_token"]

    bad_pw = api_client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "WrongPassword123!"},
    )
    unknown = api_client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": VALID_PASSWORD},
    )
    assert bad_pw.status_code == 401
    assert unknown.status_code == 401
    assert bad_pw.json()["detail"] == unknown.json()["detail"]


def test_protected_endpoint_rejects_missing_invalid_expired_and_alg_none_tokens(
    api_client: TestClient,
    db_session: Session,
) -> None:
    signup_resp = _signup(api_client)
    user_id = signup_resp.json()["user"]["id"]
    from uuid import UUID

    assert api_client.get("/api/users/me").status_code == 401
    assert (
        api_client.get("/api/users/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code
        == 401
    )
    assert (
        api_client.get("/api/users/me", headers={"Authorization": "Basic abc"}).status_code == 401
    )

    expired = create_access_token(UUID(user_id), expires_delta=timedelta(seconds=-10))
    exp_resp = api_client.get("/api/users/me", headers={"Authorization": f"Bearer {expired}"})
    assert exp_resp.status_code == 401

    # Wrong token type claim.
    settings = get_settings()
    now = datetime.now(UTC)
    wrong_type = jwt.encode(
        {
            "sub": user_id,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "type": "refresh",
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert (
        api_client.get("/api/users/me", headers={"Authorization": f"Bearer {wrong_type}"}).status_code
        == 401
    )

    # Unsigned alg=none token rejected.
    alg_none = jwt.encode(
        {
            "sub": user_id,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "type": "access",
        },
        "",
        algorithm="none",
    )
    assert (
        api_client.get("/api/users/me", headers={"Authorization": f"Bearer {alg_none}"}).status_code
        == 401
    )

    # Inactive user token rejected.
    valid_tok = signup_resp.json()["access_token"]
    user = db_session.get(User, UUID(user_id))
    assert user is not None
    user.is_active = False
    db_session.commit()
    assert (
        api_client.get("/api/users/me", headers={"Authorization": f"Bearer {valid_tok}"}).status_code
        == 401
    )
    with pytest.raises(InvalidAccessTokenError):
        authenticate_bearer_token(valid_tok, db_session)

    # Non-existent user UUID with validly signed token rejected.
    ghost_tok = create_access_token(uuid4())
    with pytest.raises(InvalidAccessTokenError):
        authenticate_bearer_token(ghost_tok, db_session)


def test_jwt_issuer_and_audience_claims_enforced(api_client: TestClient) -> None:
    signup_resp = _signup(api_client, email="claims@example.com")
    assert signup_resp.status_code == 201
    settings = get_settings()
    token = signup_resp.json()["access_token"]
    user_id = signup_resp.json()["user"]["id"]

    decoded = jwt.decode(
        token,
        settings.jwt_secret_key,
        algorithms=[settings.jwt_algorithm],
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
    )
    assert decoded["iss"] == settings.jwt_issuer
    assert decoded["aud"] == settings.jwt_audience

    now = datetime.now(UTC)
    base_claims = {
        "sub": user_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=10)).timestamp()),
        "type": "access",
    }
    bad_variants = [
        {**base_claims, "aud": settings.jwt_audience},  # missing iss
        {**base_claims, "iss": "wrong-issuer", "aud": settings.jwt_audience},
        {**base_claims, "iss": settings.jwt_issuer},  # missing aud
        {**base_claims, "iss": settings.jwt_issuer, "aud": "wrong-audience"},
    ]
    for claims in bad_variants:
        bad_tok = jwt.encode(claims, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
        assert (
            api_client.get(
                "/api/users/me",
                headers={"Authorization": f"Bearer {bad_tok}"},
            ).status_code
            == 401
        )


def test_signup_email_normalization_and_precise_integrity_error_handling(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Case-insensitive duplicate detection at service layer (bypassing EmailStr whitespace).
    signup_user(
        db_session,
        SignupRequest(email="MixedCase@Example.com", password=VALID_PASSWORD, name="First"),
    )
    dup_payload = SimpleNamespace(
        email="  mixedcase@example.com  ",
        password=VALID_PASSWORD,
        name="Second",
    )
    with pytest.raises(EmailAlreadyExistsError):
        signup_user(db_session, dup_payload)  # type: ignore[arg-type]

    # Simulated PostgreSQL email uniqueness IntegrityError -> EmailAlreadyExistsError.
    pg_email_orig = SimpleNamespace(diag=SimpleNamespace(constraint_name="ix_users_email"))
    pg_email_err = IntegrityError("INSERT INTO users", {}, pg_email_orig)  # type: ignore[arg-type]

    def _raise_email_dup() -> None:
        raise pg_email_err

    monkeypatch.setattr(db_session, "commit", _raise_email_dup)
    with pytest.raises(EmailAlreadyExistsError):
        signup_user(
            db_session,
            SignupRequest(email="race-email@example.com", password=VALID_PASSWORD, name="Race"),
        )
    assert db_session.scalar(select(User).where(User.email == "race-email@example.com")) is None

    # Simulated unrelated IntegrityError -> re-raised unchanged (NOT EmailAlreadyExistsError).
    other_orig = SimpleNamespace(diag=SimpleNamespace(constraint_name="ck_unrelated_constraint"))
    other_err = IntegrityError("INSERT INTO user_profiles", {}, other_orig)  # type: ignore[arg-type]

    def _raise_other_integrity() -> None:
        raise other_err

    monkeypatch.setattr(db_session, "commit", _raise_other_integrity)
    with pytest.raises(IntegrityError) as exc_info:
        signup_user(
            db_session,
            SignupRequest(email="other-err@example.com", password=VALID_PASSWORD, name="Other"),
        )
    assert exc_info.value is other_err
    assert db_session.scalar(select(User).where(User.email == "other-err@example.com")) is None
