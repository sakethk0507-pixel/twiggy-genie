"""Reusable FastAPI and future MCP authentication dependencies."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import InvalidAccessTokenError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import User

bearer_scheme = HTTPBearer(
    auto_error=False,
    bearerFormat="JWT",
    description="JWT access token obtained from /api/auth/login, /api/auth/signup, or /api/eval/token.",
)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def authenticate_bearer_token(token: str, db: Session) -> User:
    """Complete reusable authentication check for HTTP APIs and future MCP requests.

    Verifies:
      1. JWT signature and configured algorithm allowlist
      2. Issuer (`iss`) and audience (`aud`) claims
      3. Expiration (`exp`) and issued-at (`iat`)
      4. Access token `type == 'access'`
      5. Valid UUID `sub`
      6. User record exists and `is_active` is True
    """
    user_id = decode_access_token(token)
    user = db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
    if user is None:
        raise InvalidAccessTokenError("Invalid or expired access token.")
    return user


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> UUID:
    """Extract and cryptographically validate ONLY the JWT subject UUID.

    WARNING: Internal/helper use only. Does NOT verify user existence or `is_active`
    status. Protected API routes and future MCP handlers MUST use `get_current_user`
    or `authenticate_bearer_token`.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Authentication credentials were not provided.")

    try:
        return decode_access_token(credentials.credentials)
    except InvalidAccessTokenError as exc:
        raise _unauthorized(exc.message) from exc


def get_clock() -> datetime:
    """Injectable UTC clock dependency for deterministic availability/expiry tests."""
    return datetime.now(UTC)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate Bearer JWT and resolve the active User record."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Authentication credentials were not provided.")

    try:
        return authenticate_bearer_token(credentials.credentials, db)
    except InvalidAccessTokenError as exc:
        raise _unauthorized(exc.message) from exc
