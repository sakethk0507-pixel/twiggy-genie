"""Evaluation harness token endpoint (disabled in production)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.schemas.auth import EvalTokenRequest, EvalTokenResponse
from app.schemas.common import ErrorResponse
from app.services.auth_service import create_eval_user

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post(
    "/token",
    response_model=EvalTokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Mint a JWT for a fresh evaluation user profile",
    description=(
        "Creates an isolated user, dietary profile, and empty cart for automated evaluation "
        "and returns a standard JWT bearer token. Caller-supplied `user_id` is rejected. "
        "Explicitly controlled by `ENABLE_EVAL_TOKEN_ENDPOINT` and always disabled when "
        "`APP_ENV=production`."
    ),
    responses={
        status.HTTP_403_FORBIDDEN: {
            "model": ErrorResponse,
            "description": "Evaluation token endpoint is disabled in this environment.",
        },
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Invalid diet, allergen, city, budget, or unexpected field."
        },
    },
)
def issue_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    settings = get_settings()
    if settings.app_env.lower() == "production" or not settings.enable_eval_token_endpoint:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Evaluation token endpoint is disabled in this environment.",
        )

    _user, token = create_eval_user(db, payload.profile)
    return EvalTokenResponse(token=token)
