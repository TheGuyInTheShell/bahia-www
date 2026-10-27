"""Contratos de la API de auth (`/api/v1/auth`).

`SessionInfo` vive en `src/modules/auth/types.py` (es un concepto del módulo
auth, usado por `AuthService.session_info`); aquí se re-exporta como contrato
público de la API.
"""

from typing import Literal

from pydantic import BaseModel, Field

from src.modules.auth.types import SessionInfo


class DeviceCodeRequest(BaseModel):
    client_id: str = Field(min_length=1, max_length=100)


class DeviceDecisionRequest(BaseModel):
    user_code: str = Field(min_length=8, max_length=8)
    decision: Literal["approve", "deny"]


class TokenRequest(BaseModel):
    grant_type: Literal[
        "authorization_code",
        "urn:ietf:params:oauth:grant-type:device_code",
        "refresh_token",
    ]
    client_id: str = Field(min_length=1, max_length=100)
    code: str | None = None
    redirect_uri: str | None = None
    code_verifier: str | None = None
    device_code: str | None = None
    refresh_token: str | None = None


class DeviceCodeResponse(BaseModel):
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int = Field(gt=0)
    interval: int = Field(default=5, gt=0)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int = Field(gt=0)
    refresh_token: str
    scope: str = ""

__all__: list[str] = [
    "SessionInfo",
    "DeviceCodeRequest",
    "DeviceDecisionRequest",
    "TokenRequest",
    "DeviceCodeResponse",
    "TokenResponse",
]
