from datetime import datetime

from pydantic import BaseModel, Field


class ClientGrantData(BaseModel):
    id: int
    grant_type: str
    client_id: str
    secret_hash: str
    user_code_hash: str | None = None
    user_id: int | None = None
    redirect_uri: str | None = None
    code_challenge: str | None = None
    status: str
    expires_at: datetime
    interval_seconds: int
    last_poll_at: datetime | None = None

    model_config = {"from_attributes": True}


class CreateClientGrant(BaseModel):
    grant_type: str
    client_id: str
    secret_hash: str
    user_code_hash: str | None = None
    user_id: int | None = None
    redirect_uri: str | None = None
    code_challenge: str | None = None
    status: str
    expires_at: datetime
    interval_seconds: int = 5


class DeviceGrantResponse(BaseModel):
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int = Field(gt=0)
    interval: int = Field(default=5, gt=0)
