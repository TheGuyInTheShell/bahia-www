from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OAuthProvider = Literal["gemini", "perplexity"]
OAuthTokenAuthMethod = Literal["client_secret_post", "client_secret_basic"]


class ConfidentialOAuthClientData(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    provider: OAuthProvider
    name: str
    client_id: str
    encrypted_secret: str = Field(repr=False)
    redirect_uris: list[str]
    token_endpoint_auth_method: OAuthTokenAuthMethod


class OAuthClientProfile(BaseModel):
    provider: OAuthProvider
    name: str
    client_id: str
    redirect_uris: list[str]
    token_endpoint_auth_method: OAuthTokenAuthMethod


class CreatedOAuthClientProfile(OAuthClientProfile):
    client_secret: str = Field(repr=False)


class OAuthClientCredentials(BaseModel):
    client_id: str
    redirect_uris: list[str]
    token_endpoint_auth_method: OAuthTokenAuthMethod
    client_secret: str = Field(repr=False)
