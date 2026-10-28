
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class OpenRouterSettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: str | None = None
    classifier_model: str | None = None
    commit_normalizer_model: str | None = None
    embedding_model: str | None = None
    embedding_version: str | None = None
    embedding_dimensions: int | None = Field(default=None, ge=1, le=65536, strict=True)


class OpenRouterSettingsResponse(BaseModel):
    base_url: str
    classifier_model: str | None
    commit_normalizer_model: str | None
    embedding_model: str
    embedding_version: str
    embedding_dimensions: int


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
