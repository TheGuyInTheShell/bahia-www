"""HTTP error envelope shared by the API endpoints.

The contract shape is stable:

    {"error": {"code": "...", "message": "...", "correlation_id": "...", "details": {}}}

The status belongs to the error class: every ``BaseError`` subclass declares
its own ``status_code``, so this module never maps codes to statuses. Error
classes from middleware, rate limiting, AI providers or extension manifests
are translated here too because they already carry their status.
"""

from typing import Any
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse

from core.lib.decorators.exceptions import BaseError

CORRELATION_HEADER = "X-Correlation-Id"


def correlation_id(request: Request) -> str:
    """Correlation id of the request.

    A client-provided value is respected: it is what makes an operation
    traceable end to end.
    """
    provided = request.headers.get(CORRELATION_HEADER)
    if provided:
        return provided
    return uuid4().hex


def api_error(
    error: BaseError,
    correlation: str | None = None,
    *,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """Render a domain error as the contract's error envelope.

    The message the person sees follows the language of the request; the
    code is stable and language-independent. It is **returned**, not raised:
    the envelope lives at the root of the body, and an ``HTTPException``
    would wrap it inside ``detail``.
    """
    code = error.code
    return JSONResponse(
        status_code=error.status_code,
        content={
            "error": {
                "code": code,
                "message": str(error.message) or code,
                "correlation_id": correlation or "",
                "details": details or {},
            }
        },
    )
