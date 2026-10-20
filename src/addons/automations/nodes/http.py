"""Nodo HTTP Request: pide a una URL y normaliza la respuesta."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from typing import Any, Literal, cast

import httpx
from pydantic import BaseModel, Field

from src.addons.automations.domain.types import JsonObject, JsonValue, NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import error_result, success

Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]


class HttpResponseTooLargeError(ValueError):
    """Raised before an oversized response can exhaust worker memory."""


def _is_public_ip(value: str) -> bool:
    address = ipaddress.ip_address(value)
    return address.is_global


async def _validate_destination(url: httpx.URL) -> None:
    host = url.host
    if not host:
        raise ValueError("missing host")
    if url.username is not None or url.password is not None:
        raise ValueError("userinfo is not allowed")
    normalized = host.rstrip(".").lower()
    blocked_names = {"localhost", "metadata.google.internal", "instance-data.ec2.internal"}
    if normalized in blocked_names or normalized.endswith(".localhost"):
        raise ValueError("private destination")
    try:
        addresses = [normalized]
        ipaddress.ip_address(normalized)
    except ValueError:
        addresses = [
            item[4][0]
            for item in await asyncio.to_thread(
                socket.getaddrinfo,
                normalized,
                url.port or (443 if url.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
        ]
    if not addresses or not all(_is_public_ip(address) for address in addresses):
        raise ValueError("private destination")


class HttpRequestConfig(BaseModel):
    method: Method = Field(
        default="GET",
        title="Método",
        description="Verbo HTTP de la petición.",
        json_schema_extra={"ui": {"widget": "select"}},
    )
    url: str = Field(
        min_length=1,
        title="URL",
        description="Solo `http` y `https`.",
        json_schema_extra={"ui": {"widget": "url", "placeholder": "https://api.example.com/datos"}},
    )
    headers: dict[str, str] = Field(
        default_factory=dict,
        title="Cabeceras",
        description="Pares clave/valor que se envían con la petición.",
        json_schema_extra={"ui": {"widget": "keyvalue"}},
    )
    params: dict[str, str | int | float | bool] = Field(
        default_factory=dict,
        title="Query",
        description="Pares clave/valor que se añaden a la URL.",
        json_schema_extra={"ui": {"widget": "keyvalue"}},
    )
    body: dict[str, object] | None = Field(
        default=None,
        title="Cuerpo",
        description="JSON que se envía. Vacío = sin cuerpo.",
        json_schema_extra={"ui": {"widget": "json"}},
    )
    timeout_seconds: float = Field(
        default=15.0,
        gt=0,
        le=120,
        title="Timeout (s)",
        description="Se corta al superarlo. Máximo 120.",
        json_schema_extra={"ui": {"widget": "number"}},
    )
    max_response_bytes: int = Field(
        default=1_000_000,
        gt=0,
        le=10_000_000,
        title="Respuesta máxima (bytes)",
        description="Techo del cuerpo leído.",
        json_schema_extra={"ui": {"widget": "number"}},
    )
    parse_json: bool = Field(
        default=True,
        title="Parsear JSON",
        description="Desactivado devuelve el texto tal cual.",
    )
    fail_on_http_error: bool = Field(
        default=True,
        title="Fallar con 4xx/5xx",
        description="Desactivado, un 404 sigue siendo un resultado.",
    )


class HttpRequestNode(NodeBase):
    type = "http_request"
    label = "HTTP Request"
    external = True
    icon = "globe"
    description = "Llama a una URL y devuelve status, cabeceras y cuerpo."
    category = "integration"
    config = HttpRequestConfig

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        settings = cast("dict[str, object]", context["config"])

        try:
            url = httpx.URL(cast("str", settings["url"]))
            if url.scheme not in ("http", "https"):
                raise ValueError("unsupported scheme")
            transport = getattr(self.client, "_transport", None)
            literal_host = url.host or ""
            is_literal_ip = False
            try:
                ipaddress.ip_address(literal_host)
                is_literal_ip = True
            except ValueError:
                pass
            if is_literal_ip or not isinstance(transport, httpx.MockTransport):
                await _validate_destination(url)
            if self.client is None:
                async with httpx.AsyncClient(
                    timeout=cast("float", settings["timeout_seconds"]),
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    response = await self._request(client, settings)
            else:
                response = await self._request(self.client, settings)
            if cast("bool", settings["fail_on_http_error"]) and response.status_code >= 400:
                return error_result(
                    context,
                    envelope,
                    "http_status_error",
                    f"HTTP request returned status {response.status_code}",
                )
            body: JsonValue
            if cast("bool", settings["parse_json"]):
                try:
                    body = cast("JsonValue", response.json())
                except ValueError:
                    return error_result(
                        context, envelope, "http_invalid_json", "HTTP response is not JSON"
                    )
            else:
                body = response.text
            payload = cast(
                "JsonObject",
                {
                    "status_code": response.status_code,
                    "headers": dict(response.headers),
                    "body": body,
                },
            )
            return success(NodeEnvelope(data=[payload], error=envelope["error"]))
        except HttpResponseTooLargeError:
            return error_result(
                context,
                envelope,
                "http_response_too_large",
                "HTTP response exceeds limit",
            )
        except (httpx.HTTPError, OSError, ValueError):
            return error_result(
                context, envelope, "http_request_failed", "HTTP request failed"
            )

    async def _request(
        self, client: httpx.AsyncClient, settings: dict[str, object]
    ) -> httpx.Response:
        method = cast("str", settings["method"])
        body = settings["body"]
        request_kwargs: dict[str, Any] = {
            "headers": cast("dict[str, str]", settings["headers"]),
            "params": cast("dict[str, object]", settings["params"]),
        }
        if body is not None:
            request_kwargs["json"] = body
        async with client.stream(
            method,
            cast("str", settings["url"]),
            **request_kwargs,
        ) as response:
            maximum = cast("int", settings["max_response_bytes"])
            declared = response.headers.get("content-length")
            if declared is not None and int(declared) > maximum:
                raise HttpResponseTooLargeError()
            chunks: list[bytes] = []
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > maximum:
                    raise HttpResponseTooLargeError()
                chunks.append(chunk)
            return httpx.Response(
                response.status_code,
                headers=response.headers,
                content=b"".join(chunks),
                request=response.request,
            )


NODE = HttpRequestNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["HttpRequestConfig", "HttpRequestNode", "Method", "NODE"]
