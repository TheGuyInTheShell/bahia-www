from typing import TypeVar
from core.lib.decorators.exceptions import (
    BaseError,
    handle_service_errors,
    handle_sync_errors,
    ServiceResult as CoreServiceResult,
)

T = TypeVar("T")


class AuthError(BaseError):
    """Base exception for authentication module."""

    message = "An authentication error occurred."
    code = "AUTH_ERROR"
    status_code = 400


class AuthenticationRequiredError(AuthError):
    """The request did not present a valid access token."""

    message = "Missing or invalid credentials."
    code = "UNAUTHENTICATED"
    status_code = 401


class AuthenticationError(AuthError):
    message = "Invalid username or password."
    code = "AUTHENTICATION_FAILED"
    status_code = 400


class UserNotFoundError(AuthError):
    message = "User not found."
    code = "USER_NOT_FOUND"
    status_code = 400


class UserAlreadyExistsError(AuthError):
    message = "A user with this username or email already exists."
    code = "USER_ALREADY_EXISTS"
    status_code = 400


class TokenError(AuthError):
    message = "Invalid or expired token."
    code = "TOKEN_ERROR"
    status_code = 400


class TokenExpiredError(TokenError):
    message = "Token has expired."
    code = "TOKEN_EXPIRED"
    status_code = 400


class OAuthClientProfileError(AuthError):
    message = "The OAuth client profile is invalid."
    code = "OAUTH_CLIENT_PROFILE_INVALID"
    status_code = 422


class OAuthClientProfileNotFoundError(AuthError):
    message = "OAuth client profile not found."
    code = "OAUTH_CLIENT_PROFILE_NOT_FOUND"
    status_code = 404


class OTPError(AuthError):
    message = "Invalid OTP code."
    code = "OTP_INVALID"
    status_code = 400


# Keep ServiceResult alias for compatibility, but it now uses BaseError compatible types
ServiceResult = CoreServiceResult[T]
