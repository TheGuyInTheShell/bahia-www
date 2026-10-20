"""Contratos de la API de auth (`/api/v1/auth`).

`SessionInfo` vive en `src/modules/auth/types.py` (es un concepto del módulo
auth, usado por `AuthService.session_info`); aquí se re-exporta como contrato
público de la API.
"""

from src.modules.auth.types import SessionInfo

__all__: list[str] = [
    "SessionInfo",
]