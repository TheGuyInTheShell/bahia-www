from datetime import datetime
from enum import Enum
from typing import Union

from pydantic import BaseModel, EmailStr, field_validator


class Roles(Enum):
    SUPERADMIN = "SUPERADMIN"


class CreateUser(BaseModel):
    username: str
    role: Union[int, str]
    password: str
    email: str
    full_name: str


# PYDANTIC
class User(BaseModel):
    id: Union[int, str]
    username: str
    full_name: str
    email: EmailStr
    role: Union[int, str]

    otp_enabled: bool = False
    created_at: datetime


class UserTokenData(BaseModel):
    id: Union[int, str]
    uid: Union[int, str]
    username: str
    role: Union[int, str]
    full_name: str
    email: EmailStr
    otp_enabled: bool = False


class INUser(User):
    password: str


class UserSignIn(BaseModel):
    username: str
    password: str


class RSUserBasic(BaseModel):
    id: int
    uid: str
    username: str
    email: str
    full_name: str


class UpdateProfileRequest(BaseModel):
    full_name: str
    email: EmailStr


class UpdateUsernameRequest(BaseModel):
    username: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        if not any(c.isupper() for c in v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not any(c.islower() for c in v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not any(c.isdigit() for c in v):
            raise ValueError("Password must contain at least one number")
        return v


class ConfirmOTPRequest(BaseModel):
    code: str


class DisableOTPRequest(BaseModel):
    password: str


class OTPSetupResponse(BaseModel):
    secret: str
    provisioning_uri: str
    qr_svg: str
