"""Authentication routes: signup and login."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.exceptions import EmailAlreadyExistsError, InvalidCredentialsError
from app.db.session import get_db
from app.schemas.auth import (
    LoginRequest,
    SafeUserResponse,
    SignupRequest,
    SignupResponse,
    TokenResponse,
)
from app.schemas.common import ErrorResponse
from app.services.auth_service import authenticate_user, signup_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post(
    "/signup",
    response_model=SignupResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
    description=(
        "Creates a new user account with an Argon2id-hashed password, default dietary profile, "
        "and empty shopping cart inside one transaction. Returns safe user fields and a JWT."
    ),
    responses={
        status.HTTP_409_CONFLICT: {"model": ErrorResponse, "description": "Email already registered."},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Invalid email, weak password, or disallowed extra fields."
        },
    },
)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> SignupResponse:
    try:
        user, token = signup_user(db, payload)
    except EmailAlreadyExistsError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=exc.message) from exc

    return SignupResponse(
        user=SafeUserResponse(
            id=user.id,
            email=user.email,
            name=user.full_name,
            is_active=user.is_active,
        ),
        access_token=token,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate with email and password",
    description=(
        "Verifies credentials against the stored Argon2id password hash and returns a signed "
        "JWT access token. Uses a consistent error message for unknown emails and bad passwords."
    ),
    responses={
        status.HTTP_401_UNAUTHORIZED: {
            "model": ErrorResponse,
            "description": "Invalid email or password.",
        },
    },
)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    try:
        token = authenticate_user(db, payload)
    except InvalidCredentialsError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=exc.message,
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return TokenResponse(access_token=token)
