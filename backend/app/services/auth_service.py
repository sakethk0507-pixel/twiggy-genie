"""Authentication, signup, and evaluation-user provisioning service."""

from functools import lru_cache
import secrets
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import EmailAlreadyExistsError, InvalidCredentialsError
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Cart, DietType, User, UserProfile
from app.schemas.auth import EvalProfilePayload, LoginRequest, SignupRequest


@lru_cache(maxsize=1)
def _get_dummy_password_hash() -> str:
    """Cached dummy hash used to equalize login timing when an email does not exist."""
    return hash_password(secrets.token_urlsafe(32))


def _normalize_email(email: str) -> str:
    """Normalize email consistently before lookup and persistence."""
    return email.strip().lower()


def _is_email_unique_violation(exc: IntegrityError) -> bool:
    """Return True only when the violated constraint is users.email uniqueness."""
    orig = getattr(exc, "orig", None)
    diag = getattr(orig, "diag", None)
    constraint_name = getattr(diag, "constraint_name", None)
    if constraint_name is not None:
        return constraint_name in {"ix_users_email", "uq_users_email"}

    message = str(orig or exc).lower()
    return (
        "ix_users_email" in message
        or "uq_users_email" in message
        or "unique constraint failed: users.email" in message
    )


def signup_user(session: Session, payload: SignupRequest) -> tuple[User, str]:
    """Create a user, default profile, and empty cart atomically, returning (user, jwt)."""
    normalized_email = _normalize_email(str(payload.email))
    existing = session.scalar(select(User.id).where(User.email == normalized_email))
    if existing is not None:
        raise EmailAlreadyExistsError("An account with this email already exists.")

    user = User(
        email=normalized_email,
        full_name=payload.name,
        hashed_password=hash_password(payload.password),
        is_active=True,
    )
    try:
        session.add(user)
        session.flush()

        profile = UserProfile(
            user_id=user.id,
            diet=DietType.VEG.value,
            allergens=[],
            city=payload.city,
            default_budget=None,
        )
        cart = Cart(user_id=user.id, restaurant_id=None, version=1)
        session.add_all([profile, cart])
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if _is_email_unique_violation(exc):
            raise EmailAlreadyExistsError("An account with this email already exists.") from exc
        raise
    except Exception:
        session.rollback()
        raise

    token = create_access_token(user.id)
    return user, token


def authenticate_user(session: Session, payload: LoginRequest) -> str:
    """Verify email/password and return a signed JWT access token."""
    normalized_email = _normalize_email(str(payload.email))
    user = session.scalar(select(User).where(User.email == normalized_email))
    if user is None:
        # Always perform Argon2id verification to reduce user-enumeration timing signals.
        verify_password(payload.password, _get_dummy_password_hash())
        raise InvalidCredentialsError("Invalid email or password.")

    if not verify_password(payload.password, user.hashed_password) or not user.is_active:
        raise InvalidCredentialsError("Invalid email or password.")

    return create_access_token(user.id)


def create_eval_user(session: Session, profile_payload: EvalProfilePayload) -> tuple[User, str]:
    """Provision a fresh isolated evaluation user, profile, and cart, returning (user, jwt)."""
    user = User(
        email=f"eval-{uuid4().hex}@eval.example.com",
        full_name="Evaluation User",
        # Random unguessable password hashed with Argon2id; never returned or logged.
        hashed_password=hash_password(secrets.token_urlsafe(32)),
        is_active=True,
    )
    try:
        session.add(user)
        session.flush()

        profile = UserProfile(
            user_id=user.id,
            diet=profile_payload.diet.value,
            allergens=list(profile_payload.allergens),
            city=profile_payload.city,
            default_budget=profile_payload.budget,
        )
        cart = Cart(user_id=user.id, restaurant_id=None, version=1)
        session.add_all([profile, cart])
        session.commit()
    except Exception:
        session.rollback()
        raise

    token = create_access_token(user.id)
    return user, token
