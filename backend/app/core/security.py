"""Argon2id password hashing and JWT access-token helpers."""

from datetime import UTC, datetime, timedelta
from functools import lru_cache
from uuid import UUID, uuid4

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
import jwt
from jwt import PyJWTError

from app.core.config import get_settings
from app.core.exceptions import InvalidAccessTokenError


@lru_cache(maxsize=1)
def get_password_hasher() -> PasswordHasher:
    """Create and cache an Argon2id password hasher from settings."""
    settings = get_settings()
    return PasswordHasher(
        time_cost=settings.argon2_time_cost,
        memory_cost=settings.argon2_memory_cost_kib,
        parallelism=settings.argon2_parallelism,
        type=Type.ID,
    )


def clear_security_cache() -> None:
    """Clear cached security helpers (useful when settings change in tests)."""
    get_password_hasher.cache_clear()


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return get_password_hasher().hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    try:
        return get_password_hasher().verify(hashed_password, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(
    user_id: UUID,
    *,
    expires_delta: timedelta | None = None,
) -> str:
    """Create a signed JWT access token bound to `user_id`."""
    settings = get_settings()
    now = datetime.now(UTC)
    lifetime = (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.jwt_access_token_expire_minutes)
    )
    payload = {
        "sub": str(user_id),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + lifetime).timestamp()),
        "jti": str(uuid4()),
        "type": "access",
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> UUID:
    """Validate a JWT access token (signature, iss, aud, exp, type, sub) and return user UUID."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "iat", "exp", "type", "iss", "aud"]},
        )
    except PyJWTError as exc:
        raise InvalidAccessTokenError("Invalid or expired access token.") from exc

    if payload.get("type") != "access":
        raise InvalidAccessTokenError("Invalid token type.")

    subject = payload.get("sub")
    if not isinstance(subject, str):
        raise InvalidAccessTokenError("Invalid token subject.")

    try:
        return UUID(subject)
    except ValueError as exc:
        raise InvalidAccessTokenError("Invalid token subject.") from exc
