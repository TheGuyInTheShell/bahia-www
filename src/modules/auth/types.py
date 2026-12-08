from pydantic import BaseModel


class TokenData(BaseModel):
    sub: str
    email: str | None = None
    id: int | str | None = None
    uid: str | None = None
    role: int | str | None = None
    full_name: str | None = None
    exp: float | int | None = None
    iat: float | int | None = None
    jti: str | None = None
    iss: str | None = None
    type: str | None = None
    client_id: str | None = None
    sid: str | None = None
    scope: str | None = None
    otp_enabled: bool = False


class SessionInfo(BaseModel):
    """Información temporal de la sesión abierta (claims + TTLs del JWT).

    Expone solo claims no sensibles y marcas de tiempo — nunca el token.
    Alimenta el heartbeat del frontend y futuras UIs de sesión.
    """

    sub: str
    email: str | None = None
    id: int | str | None = None
    role: int | str | None = None
    full_name: str | None = None
    issued_at: int | None = None
    expires_at: int | None = None
    seconds_remaining: int = 0
    has_refresh_cookie: bool = False
