"""Cached, capability-aware OpenRouter model catalog."""

import time
from typing import Literal

import httpx
from pydantic import BaseModel

from core.config.settings import settings
from .constants import DEFAULT_OPENROUTER_BASE_URL

ModelCapability = Literal["classifier", "embedding", "jev-decision", "commit-normalizer"]


class CatalogModel(BaseModel):
    id: str
    name: str
    provider: str | None = None
    input_modalities: list[str]
    output_modalities: list[str]
    supported_parameters: list[str]
    compatible: bool
    input_price_per_million: float | None = None
    output_price_per_million: float | None = None


class ModelCatalogResult(BaseModel):
    data: list[CatalogModel]
    error: str | None = None


class OpenRouterModelCatalog:
    """Fetch and cache public model metadata; selections are never cached here."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        client: httpx.AsyncClient | None = None,
        ttl_seconds: int = 900,
    ):
        self._base_url = (base_url or DEFAULT_OPENROUTER_BASE_URL).rstrip("/")
        self._api_key = api_key if api_key is not None else settings.OPENROUTER_API_KEY
        self._client = client
        self._ttl_seconds = ttl_seconds
        self._cached_models: list[CatalogModel] | None = None
        self._cached_at = 0.0

    async def list_models(
        self,
        capability: ModelCapability,
        query: str = "",
        refresh: bool = False,
    ) -> ModelCatalogResult:
        try:
            models = await self._fetch_models(refresh)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return ModelCatalogResult(data=[], error="OpenRouter model catalog is unavailable.")

        needle = query.strip().casefold()
        return ModelCatalogResult(
            data=[
                model
                for model in models
                if self._supports(model, capability)
                and (not needle or needle in model.id.casefold() or needle in model.name.casefold())
            ]
        )

    async def _fetch_models(self, refresh: bool) -> list[CatalogModel]:
        if (
            not refresh
            and self._cached_models is not None
            and time.monotonic() - self._cached_at < self._ttl_seconds
        ):
            return self._cached_models

        headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        if self._client:
            response = await self._client.get(f"{self._base_url}/models", headers=headers)
        else:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(f"{self._base_url}/models", headers=headers)
        response.raise_for_status()
        payload = response.json()
        rows = payload["data"]
        if not isinstance(rows, list):
            raise ValueError("OpenRouter catalog data must be a list")

        if not any(row.get("id") == "typesafe/jev-1.13" for row in rows):
            try:
                decision_response = await self._request(
                    f"{self._base_url}/models/typesafe/jev-1.13/endpoints", headers
                )
                decision_data = decision_response.json().get("data") or {}
                endpoints = decision_data.get("endpoints") or []
                if endpoints:
                    rows.append(
                        {
                            "id": decision_data.get("id", "typesafe/jev-1.13"),
                            "name": decision_data.get("name", "TypeSafe: Jev 1.13"),
                            "architecture": decision_data.get("architecture") or {},
                            "supported_parameters": endpoints[0].get(
                                "supported_parameters", []
                            ),
                            "provider": endpoints[0].get("provider_name"),
                        }
                    )
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                # The direct endpoint route is optional for other catalog data.
                pass

        parsed: list[CatalogModel] = []
        for row in rows:
            architecture = row.get("architecture") or {}
            modalities = architecture.get("input_modalities") or []
            output_modalities = architecture.get("output_modalities") or []
            pricing = row.get("pricing") or {}
            parsed.append(
                CatalogModel(
                    id=row["id"],
                    name=row.get("name") or row["id"],
                    provider=row.get("provider") or row.get("author"),
                    input_modalities=list(modalities),
                    output_modalities=list(output_modalities),
                    supported_parameters=list(row.get("supported_parameters") or []),
                    compatible=(
                        "text" in modalities
                        and "text" in output_modalities
                        and bool(
                            {"response_format", "structured_outputs"}
                            & set(row.get("supported_parameters") or [])
                        )
                    ),
                    input_price_per_million=self._price_per_million(pricing, "prompt"),
                    output_price_per_million=self._price_per_million(
                        pricing, "completion"
                    ),
                )
            )
        self._cached_models = parsed
        self._cached_at = time.monotonic()
        return parsed

    async def _request(self, url: str, headers: dict[str, str]) -> httpx.Response:
        if self._client:
            response = await self._client.get(url, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=15.0) as client:
                response = await client.get(url, headers=headers)
        response.raise_for_status()
        return response

    @staticmethod
    def _price_per_million(pricing: dict, key: str) -> float | None:
        """OpenRouter publica dólares por token; el panel muestra por millón."""
        value = pricing.get(key)
        if value in (None, ""):
            return None
        try:
            return round(float(value) * 1_000_000, 6)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _supports(model: CatalogModel, capability: ModelCapability) -> bool:
        if capability == "embedding":
            return "text" in model.input_modalities and "embedding" in model.output_modalities
        if capability == "jev-decision":
            return "decisions" in model.output_modalities
        return model.compatible
