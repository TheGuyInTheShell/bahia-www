import base64
import binascii
import hmac
import json
from collections import OrderedDict
from dataclasses import dataclass, field
from time import monotonic
from typing import Literal, cast
from urllib.parse import unquote_plus, urlsplit

import httpx
from fastapi import Request

from core.config.settings import settings
from src.modules.auth.oauth_clients import safe_oauth_redirect_uri, trusted_cimd_host

OAuthTokenAuthMethod = Literal[
    "none", "client_secret_post", "client_secret_basic"
]
_CIMD_CACHE: OrderedDict[str, tuple[float, dict[str, object]]] = OrderedDict()
_CIMD_CACHE_TTL_SECONDS = 300


@dataclass(frozen=True)
class OAuthClient:
    client_id: str
    redirect_uris: tuple[str, ...]
    token_endpoint_auth_method: OAuthTokenAuthMethod
    client_secret: str | None = field(repr=False)
    is_mcp: bool
    dynamic_loopback: bool = False


def _safe_redirect_uri(uri: object) -> bool:
    return safe_oauth_redirect_uri(uri)


def _metadata_redirects(metadata: object) -> tuple[str, ...] | None:
    if not isinstance(metadata, dict):
        return None
    metadata_data = cast(dict[str, object], metadata)
    redirects = metadata_data.get("redirect_uris")
    if (
        not isinstance(redirects, list)
        or not redirects
        or len(redirects) > 20
        or not all(_safe_redirect_uri(uri) for uri in redirects)
    ):
        return None
    return tuple(uri for uri in redirects if isinstance(uri, str))


async def fetch_cimd_metadata(client_id: str) -> dict[str, object] | None:
    """Fetch only trusted HTTPS CIMD documents, without following redirects."""
    if len(client_id) > 100 or trusted_cimd_host(client_id) is None:
        return None
    cached = _CIMD_CACHE.get(client_id)
    if cached is not None:
        expires_at, metadata = cached
        if expires_at > monotonic():
            _CIMD_CACHE.move_to_end(client_id)
            return metadata
        del _CIMD_CACHE[client_id]
    try:
        async with httpx.AsyncClient(
            timeout=3,
            follow_redirects=False,
            trust_env=False,
        ) as client:
            async with client.stream(
                "GET",
                client_id,
                headers={"Accept": "application/json"},
            ) as response:
                if response.status_code != 200:
                    return None
                content_length = response.headers.get("content-length")
                if content_length and int(content_length) > 16_384:
                    return None
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > 16_384:
                        return None
        metadata = json.loads(body)
    except (httpx.HTTPError, ValueError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    grant_types = metadata.get("grant_types") if isinstance(metadata, dict) else None
    response_types = (
        metadata.get("response_types") if isinstance(metadata, dict) else None
    )
    if (
        not isinstance(metadata, dict)
        or metadata.get("client_id") != client_id
        or metadata.get("token_endpoint_auth_method") != "none"
        or (
            grant_types is not None
            and (
                not isinstance(grant_types, list)
                or "authorization_code" not in grant_types
            )
        )
        or (
            response_types is not None
            and (
                not isinstance(response_types, list)
                or "code" not in response_types
            )
        )
        or _metadata_redirects(metadata) is None
    ):
        return None
    metadata_data = cast(dict[str, object], metadata)
    _CIMD_CACHE[client_id] = (
        monotonic() + _CIMD_CACHE_TTL_SECONDS,
        metadata_data,
    )
    _CIMD_CACHE.move_to_end(client_id)
    while len(_CIMD_CACHE) > 64:
        _CIMD_CACHE.popitem(last=False)
    return metadata_data


async def resolve_oauth_client(client_id: str) -> OAuthClient | None:
    if not client_id or len(client_id) > 100:
        return None
    if client_id == settings.AUTH_EXTENSION_CLIENT_ID:
        redirects = tuple(
            uri.strip()
            for uri in settings.AUTH_EXTENSION_REDIRECT_URIS.split(",")
            if uri.strip()
        )
        return OAuthClient(client_id, redirects, "none", None, False)
    if client_id == settings.AUTH_MCP_CLIENT_ID:
        return OAuthClient(
            client_id,
            (),
            "none",
            None,
            True,
            dynamic_loopback=True,
        )
    confidential = settings.AUTH_OAUTH_CONFIDENTIAL_CLIENTS.get(client_id)
    if confidential is not None:
        return OAuthClient(
            client_id,
            tuple(confidential.redirect_uris),
            confidential.token_endpoint_auth_method,
            confidential.client_secret.get_secret_value(),
            True,
        )
    from core.lib.register.container import resolve
    from src.modules.auth.confidential_clients.services import (
        ConfidentialOAuthClientService,
    )

    profile, error = await resolve(ConfidentialOAuthClientService).get_credentials(
        client_id
    )
    if error is None and profile is not None:
        return OAuthClient(
            profile.client_id,
            tuple(profile.redirect_uris),
            profile.token_endpoint_auth_method,
            profile.client_secret,
            True,
        )
    metadata = await fetch_cimd_metadata(client_id)
    redirects = _metadata_redirects(metadata)
    if redirects is None:
        return None
    return OAuthClient(client_id, redirects, "none", None, True)


async def authenticate_oauth_client(
    request: Request,
    client_id: str | None,
    client_secret: str | None,
) -> OAuthClient | None:
    authorization = request.headers.get("authorization", "")
    basic_credentials = None
    if authorization:
        scheme, _, encoded = authorization.partition(" ")
        if scheme.lower() != "basic" or not encoded or client_secret is not None:
            return None
        try:
            decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
            encoded_id, encoded_secret = decoded.split(":", 1)
            basic_credentials = (
                unquote_plus(encoded_id),
                unquote_plus(encoded_secret),
            )
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return None
    if basic_credentials:
        basic_id, client_secret = basic_credentials
        if client_id is not None and client_id != basic_id:
            return None
        client_id = basic_id
    if not client_id:
        return None
    client = await resolve_oauth_client(client_id)
    if client is None:
        return None
    if client.token_endpoint_auth_method == "none":
        return client if client_secret is None and not authorization else None
    if client.client_secret is None or client_secret is None:
        return None
    if client.token_endpoint_auth_method == "client_secret_basic" and not basic_credentials:
        return None
    if client.token_endpoint_auth_method == "client_secret_post" and authorization:
        return None
    if not hmac.compare_digest(
        client.client_secret.encode("utf-8"),
        client_secret.encode("utf-8"),
    ):
        return None
    return client


def oauth_redirect_allowed(client: OAuthClient, redirect_uri: str) -> bool:
    if len(redirect_uri) > 500:
        return False
    if client.dynamic_loopback:
        try:
            parsed = urlsplit(redirect_uri)
            port = parsed.port
        except ValueError:
            return False
        return (
            parsed.scheme == "http"
            and parsed.hostname in {"localhost", "127.0.0.1"}
            and port is not None
            and 1 <= port <= 65535
            and parsed.path in {"/callback", "/mcp/oauth/callback"}
            and parsed.username is None
            and parsed.password is None
            and not parsed.query
            and not parsed.fragment
        )
    return redirect_uri in client.redirect_uris
