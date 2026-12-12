"""Registro de peticiones HTTP para localizar clientes mal configurados.

Una llamada incorrecta se reconoce por lo que envía el cliente: método, ruta,
``Host``, dirección de origen y ``User-Agent``. El middleware registra siempre
las peticiones que no encuentran ruta y las de health que no responden 2xx;
el resto solo se registra con ``DEBUG_TRACE`` activo.
"""

import json
import time
import uuid

from loguru import logger
from mcp.types import InitializeResult, ListToolsResult
from pydantic import ValidationError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from core.config.settings import settings
from .trace import bind_correlation, reset_correlation, trace

CORRELATION_HEADER = b"x-correlation-id"

#: Marca que distingue estos registros del resto de la aplicación.
PREFIX = "request_trace"

#: Las peticiones de health se vigilan: son las que consultan las probes.
HEALTH_MARKER = "health"
MCP_ERROR_BODY_LIMIT = 8192
MCP_DIAGNOSTIC_BODY_LIMIT = 65536


def _mcp_handshake_fields(request_body: bytes, response_body: bytes) -> dict[str, object]:
    """Expose only schema-validated handshake metadata, never RPC payloads."""
    try:
        request = json.loads(request_body)
    except (ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {}
    method = request.get("method")
    if (
        not isinstance(method, str)
        or method not in {"initialize", "tools/list"}
        or request.get("id") is None
    ):
        return {}
    fields: dict[str, object] = {"mcp_method": method}
    candidates = [response_body] + [
        line[5:].strip()
        for line in response_body.splitlines()
        if line.startswith(b"data:")
    ]
    for candidate in candidates:
        try:
            response = json.loads(candidate)
        except (ValueError, UnicodeDecodeError):
            continue
        if (
            not isinstance(response, dict)
            or response.get("jsonrpc") != "2.0"
            or response.get("id") != request["id"]
        ):
            continue
        fields["mcp_rpc_success"] = False
        if "error" in response:
            return fields
        try:
            if method == "initialize":
                initialized = InitializeResult.model_validate(response.get("result"))
                fields["mcp_server_name"] = initialized.serverInfo.name
                fields["mcp_negotiated_protocol"] = initialized.protocolVersion
            else:
                tools = ListToolsResult.model_validate(response.get("result"))
                fields["mcp_tool_count"] = len(tools.tools)
        except ValidationError:
            return fields
        fields["mcp_rpc_success"] = True
        return fields
    return fields


def _mcp_failure_category(
    status: int,
    body: bytes,
    authorization_present: bool,
    auth_challenge_present: bool,
) -> str:
    """Resume errores MCP sin registrar mensajes ni contenido de usuario."""
    if status == 401:
        if not auth_challenge_present:
            return "other_http_401"
        return (
            "bearer_token_rejected"
            if authorization_present
            else "bearer_token_missing"
        )
    try:
        payload = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "non_json_mcp_error"

    error = payload.get("error") if isinstance(payload, dict) else None
    message = error.get("message", "") if isinstance(error, dict) else ""
    if message.startswith("Parse error:"):
        return "json_parse_error"
    if message.startswith("Validation error:"):
        return "json_rpc_validation_error"
    if message == "Bad Request: Missing session ID":
        return "missing_session_id"
    if message.startswith("Bad Request: Unsupported protocol version:"):
        return "unsupported_protocol_version"
    return "other_mcp_bad_request"


def _header(scope: Scope, name: bytes) -> str:
    """Valor de un header del scope, o cadena vacía."""
    for key, value in scope.get("headers", []):
        if key.lower() == name:
            return value.decode("latin-1")
    return ""


class RequestTraceMiddleware:
    """Registra la petición entrante y el estado con el que termina."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        token = bind_correlation(
            _header(scope, CORRELATION_HEADER) or uuid.uuid4().hex
        )
        started = time.perf_counter()
        status = 0
        error = ""
        response_headers: dict[bytes, bytes] = {}
        mcp_error_body = bytearray()
        is_mcp = path == "/mcp" or path.startswith("/mcp/")
        authorization_present = bool(_header(scope, b"authorization"))
        diagnose_mcp = is_mcp and settings.DEBUG_TRACE and scope.get("method") == "POST"
        mcp_request_body = bytearray()
        mcp_response_body = bytearray()

        async def receive_wrapper() -> Message:
            message = await receive()
            if diagnose_mcp and message["type"] == "http.request":
                remaining = MCP_DIAGNOSTIC_BODY_LIMIT - len(mcp_request_body)
                mcp_request_body.extend(message.get("body", b"")[:remaining])
            return message

        async def send_wrapper(message: Message) -> None:
            nonlocal status, response_headers
            if message["type"] == "http.response.start":
                status = message["status"]
                response_headers = dict(message.get("headers", []))
            elif (
                is_mcp
                and status in (400, 401)
                and message["type"] == "http.response.body"
                and len(mcp_error_body) < MCP_ERROR_BODY_LIMIT
            ):
                remaining = MCP_ERROR_BODY_LIMIT - len(mcp_error_body)
                mcp_error_body.extend(message.get("body", b"")[:remaining])
            if diagnose_mcp and message["type"] == "http.response.body":
                remaining = MCP_DIAGNOSTIC_BODY_LIMIT - len(mcp_response_body)
                mcp_response_body.extend(message.get("body", b"")[:remaining])
            await send(message)

        try:
            await self.app(scope, receive_wrapper, send_wrapper)
        except Exception as exc:
            # El error middleware vive por dentro: aquí aún no hay respuesta.
            status = 500
            error = type(exc).__name__
            raise
        finally:
            fields: dict[str, object] = {
                "method": scope.get("method", ""),
                "path": path,
                "query": "[redacted]" if scope.get("query_string") else "",
                "host": _header(scope, b"host"),
                "forwarded_for": _header(scope, b"x-forwarded-for"),
                "client": (scope.get("client") or ("", 0))[0],
                "user_agent": _header(scope, b"user-agent"),
                "status": status,
                "error": error,
                "elapsed_ms": round((time.perf_counter() - started) * 1000, 1),
            }
            if is_mcp:
                if diagnose_mcp:
                    fields.update(
                        _mcp_handshake_fields(
                            bytes(mcp_request_body), bytes(mcp_response_body)
                        )
                    )
                fields.update(
                    {
                        "authorization_present": authorization_present,
                        "content_type": _header(scope, b"content-type"),
                        "accept": _header(scope, b"accept"),
                        "mcp_protocol_version": _header(
                            scope, b"mcp-protocol-version"
                        ),
                        "mcp_session_id_present": bool(
                            _header(scope, b"mcp-session-id")
                        ),
                    }
                )
                if status in (400, 401):
                    fields["mcp_failure"] = _mcp_failure_category(
                        status,
                        bytes(mcp_error_body),
                        authorization_present,
                        b"www-authenticate" in response_headers,
                    )
                    fields["www_authenticate_present"] = (
                        b"www-authenticate" in response_headers
                    )
            suspicious = status in (404, 405) or (
                HEALTH_MARKER in path and not 200 <= status < 300
            )
            if suspicious:
                rendered = json.dumps(fields, ensure_ascii=False, sort_keys=True)
                logger.warning(f"{PREFIX} {rendered}")
            else:
                trace("request", **fields)
            reset_correlation(token)
