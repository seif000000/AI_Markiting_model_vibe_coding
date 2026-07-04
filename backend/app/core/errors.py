"""Domain-level exceptions and their HTTP mapping.

Business/service code raises these plain exceptions; a single handler in main.py
translates them to HTTP responses. The domain never imports FastAPI.
"""
from __future__ import annotations


class AppError(Exception):
    """Base application error."""

    status_code: int = 400
    code: str = "app_error"

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class BadRequestError(AppError):
    status_code = 400
    code = "bad_request"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class AuthError(AppError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class ProviderError(AppError):
    """Raised when an AI/media provider fails."""

    status_code = 502
    code = "provider_error"


class ConfigurationError(AppError):
    status_code = 500
    code = "configuration_error"
