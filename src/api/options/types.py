
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.modules.auth.confidential_clients.schemas import (
    OAuthProvider,
    OAuthTokenAuthMethod,
)


class OpenRouterSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str | None = None
    classifier_model: str | None = None
    clear_classifier_model: bool = False
    commit_normalizer_model: str | None = None
    commit_normalizer_mapping: dict[str, str] | None = None
    embedding_model: str | None = None
    embedding_version: str | None = None
    embedding_dimensions: int | None = Field(default=None, ge=1, le=65536, strict=True)
    find_budget: int | None = Field(default=None, ge=0, strict=True)
    search_budget: int | None = Field(default=None, ge=0, strict=True)
    search_one_budget: int | None = Field(default=None, ge=0, strict=True)
    synthesis_budget: int | None = Field(default=None, ge=0, strict=True)


class OpenRouterSettingsResponse(BaseModel):
    base_url: str
    classifier_model: str | None
    commit_normalizer_model: str | None
    commit_normalizer_mapping: dict[str, str]
    embedding_model: str
    embedding_version: str
    embedding_dimensions: int
    find_budget: int
    search_budget: int
    search_one_budget: int
    synthesis_budget: int


class OpenRouterProbeRequest(BaseModel):
    model: str = Field(min_length=1, max_length=200)


class OpenRouterProbeResponse(BaseModel):
    status: Literal[
        "json", "not_json", "timeout", "rate_limited", "unavailable", "error"
    ]
    model: str
    routed_model: str
    latency_ms: int
    content: str
    payload: dict[str, Any] | list[Any] | None
    message: str


class ModelCatalogItem(BaseModel):
    id: str
    name: str
    provider: str | None
    input_modalities: list[str]
    output_modalities: list[str]
    supported_parameters: list[str]
    compatible: bool
    input_price_per_million: float | None = None
    output_price_per_million: float | None = None


class ModelCatalogResponse(BaseModel):
    data: list[ModelCatalogItem]
    error: str | None = None


ModelCapability = Literal["classifier", "embedding", "jev-decision", "commit-normalizer"]


class OAuthClientProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: OAuthProvider
    name: str = Field(min_length=1, max_length=100)
    redirect_uris: list[str] = Field(min_length=1, max_length=20)
    token_endpoint_auth_method: OAuthTokenAuthMethod


class OAuthClientProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    redirect_uris: list[str] = Field(min_length=1, max_length=20)
    token_endpoint_auth_method: OAuthTokenAuthMethod


class OAuthClientProfileDeleteResponse(BaseModel):
    deleted: bool
