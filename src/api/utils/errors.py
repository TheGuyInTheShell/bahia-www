"""Sobre de error del contrato HTTP.

El contrato de `001-two-chat-workspace-flow` define la forma del error:

    {"error": {"code": "...", "message": "...", "correlation_id": "...", "details": {}}}

Los códigos son de dominio y estables; el estado HTTP se deriva del código
para que el cliente no tenga que adivinarlo.
"""

from typing import Any

from fastapi.responses import JSONResponse

from core.lib.decorators.exceptions import BaseError

# Estado HTTP por código de dominio.
STATUS_BY_CODE: dict[str, int] = {
    # Permisos y visibilidad
    "CAPABILITY_DENIED": 403,
    "AUTHORIZATION_ERROR": 403,
    "ACTOR_IMPERSONATION_DENIED": 403,
    "WORKSPACE_NOT_FOUND": 404,
    "MEMBERSHIP_NOT_FOUND": 404,
    "ACTOR_PROFILE_NOT_FOUND": 404,
    "ACTOR_PROFILE_REQUIRED": 409,
    "INVITATION_INVALID": 404,
    "INVITATION_EXPIRED": 409,
    "INVITATION_REVOKED": 409,
    "INVITATION_ALREADY_REDEEMED": 409,
    "OPERATION_NOT_FOUND": 404,
    "SESSION_NOT_FOUND": 404,
    "SESSION_NOT_ACTIVE": 409,
    "RECIPIENT_NOT_FOUND": 404,
    "DOCUMENT_NOT_FOUND": 404,
    "KNOWLEDGE_DOCUMENT_NOT_FOUND": 404,
    "KNOWLEDGE_AREA_NOT_FOUND": 404,
    "KNOWLEDGE_ACTOR_PROFILE_NOT_FOUND": 404,
    "AREA_NOT_CONFIGURED": 409,
    "COMMIT_OPERATION_NOT_FOUND": 404,
    "COMMIT_NOT_PREPARED": 409,
    "COMMIT_ALREADY_COMMITTED": 409,
    # Validación y conflictos
    "VALIDATION_FAILED": 422,
    "IDEMPOTENCY_KEY_REQUIRED": 400,
    "IDEMPOTENCY_KEY_REUSED": 409,
    "REVISION_CONFLICT": 409,
    "MESSAGE_TOO_LARGE": 413,
    "WORKSPACE_ARCHIVED": 409,
    # Extension domain manifests
    "MANIFEST_NOT_FOUND": 404,
    "MANIFEST_VERSION_CONFLICT": 409,
    "UNSUPPORTED_DOMAIN": 404,
    # Proveedores y límites
    "PROVIDER_TIMEOUT": 504,
    "PROVIDER_UNAVAILABLE": 503,
    "INVALID_PROVIDER_OUTPUT": 502,
    "RATE_LIMITED": 429,
    "CLARIFICATION_REQUIRED": 409,
}

DEFAULT_STATUS = 400


def status_for_code(code: str) -> int:
    """Estado HTTP asociado a un código de dominio."""
    return STATUS_BY_CODE.get(code, DEFAULT_STATUS)


def api_error(
    error: BaseError,
    correlation_id: str | None = None,
    status_code: int | None = None,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    """Convierte un error de dominio en el sobre de error del contrato.

    El mensaje que ve la persona va en el idioma de su solicitud; los
    códigos son estables y no dependen del idioma.

    Se **devuelve**, no se lanza: el sobre del contrato vive en la raíz
    del body, y una ``HTTPException`` lo envolvería en ``detail``.
    """
    code = getattr(error, "code", "SYSTEM_ERROR")
    resolved_status = status_code if status_code is not None else status_for_code(code)
    return JSONResponse(
        status_code=resolved_status,
        content={
            "error": {
                "code": code,
                "message": str(getattr(error, "message", "")) or code,
                "correlation_id": correlation_id or "",
                "details": details or {},
            }
        },
    )
