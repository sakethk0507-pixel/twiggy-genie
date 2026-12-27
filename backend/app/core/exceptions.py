"""Domain exceptions mapped to HTTP errors at the API boundary."""


class AppError(Exception):
    """Base domain error."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class EmailAlreadyExistsError(AppError):
    """Raised when registering with an already-registered email address."""


class InvalidCredentialsError(AppError):
    """Raised when login credentials are invalid or user is inactive."""


class InvalidAccessTokenError(AppError):
    """Raised when a JWT access token is missing, malformed, invalid, or expired."""


class ResourceNotFoundError(AppError):
    """Raised when a resource does not exist or is not owned by the authenticated user."""


class AddressInUseError(AppError):
    """Raised when an address cannot be deleted due to existing foreign key references."""


class PolicyViolationError(AppError):
    """Raised when a commerce rule (diet, allergen, availability, address) is violated."""


class ConflictError(AppError):
    """Raised on cart restaurant conflict, stale confirmation, duplicate order, or bad transition."""


class FeatureDisabledError(AppError):
    """Raised when a dev/eval-only endpoint is disabled in the current environment."""
