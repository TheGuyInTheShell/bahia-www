"""Sobre de error del contrato HTTP.

El contrato de `001-two-chat-workspace-flow` define la forma del error:

    {"error": {"code": "...", "message": "...", "correlation_id": "...", "details": {}}}

Los códigos son de dominio y estables; el estado HTTP se deriva del código
para que el cliente no tenga que adivinarlo.

Este diccionario solo cubre errores de dominio que el API traduce. Los
errores de middleware, rate limit, proveedores AI y manifiestos de
extensión pertenecen a su propia capa: cada clase declara su
``status_code`` y ``api_error`` lo respeta.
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
    "AREA_NOT_FOUND": 404,
    "CATEGORY_NOT_PROMOTABLE": 422,
    "COMMIT_OPERATION_NOT_FOUND": 404,
    "COMMIT_NOT_PREPARED": 409,
    "COMMIT_ALREADY_COMMITTED": 409,
    "COMMIT_CONFLICT": 409,
    "COMMIT_FAILED": 500,
    "COMMIT_PREPARATION_FAILED": 422,
    "SPECIALIST_FAILED": 502,
    # Validación y conflictos
    "VALIDATION_FAILED": 422,
    "IDEMPOTENCY_KEY_REQUIRED": 400,
    "IDEMPOTENCY_KEY_REUSED": 409,
    "REVISION_CONFLICT": 409,
    "MESSAGE_TOO_LARGE": 413,
    "WORKSPACE_ARCHIVED": 409,
    "SYSTEM_ERROR": 500,
}

DEFAULT_STATUS = 400


def status_for_code(code: str) -> int:
    """Estado HTTP asociado a un código de dominio."""
    return STATUS_BY_CODE.get(code, DEFAULT_STATUS)


def _layer_owned_status(error: BaseError) -> int | None:
    """Estado declarado por la propia capa, ignorando el default de ``BaseError``.

    Los errores de proveedor, plataforma o manifiesto declaran ``status_code``
    en su clase. Los errores API/dominio no lo declaran y se resuelven con el
    diccionario de códigos.
    """
    for cls in type(error).__mro__:
        if cls is BaseError:
            return None
        value = cls.__dict__.get("status_code")
        if value is not None:
            return value
    return None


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
    if status_code is not None:
        resolved_status = status_code
    else:
        # La capa que define el error es dueña de su estado HTTP; el
        # diccionario resuelve los códigos de dominio del API.
        resolved_status = (
            _layer_owned_status(error)
            or STATUS_BY_CODE.get(code)
            or DEFAULT_STATUS
        )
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
