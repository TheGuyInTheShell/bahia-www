from datetime import datetime

from pydantic import BaseModel


class ClientSessionData(BaseModel):
    id: int
    sid: str
    client_id: str
    user_id: int
    refresh_hash: str
    expires_at: datetime
    revoked_at: datetime | None = None

    model_config = {"from_attributes": True}


class CreateClientSession(BaseModel):
    sid: str
    client_id: str
    user_id: int
    refresh_hash: str
    expires_at: datetime
