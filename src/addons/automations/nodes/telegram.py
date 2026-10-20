"""Nodo Telegram: envía un texto del envelope a un chat.

El token nunca vive en la config del grafo: sale del entorno en runtime, así
que un draft exportado no lleva credenciales (spec 020, security.md).
"""

from __future__ import annotations

import os
from typing import Literal, cast

import httpx
from pydantic import BaseModel, Field

from src.addons.automations.domain.types import JsonObject, NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.registry import register_node
from src.addons.automations.runtime.results import error_result, success

ParseMode = Literal["HTML", "Markdown", "MarkdownV2"]


class TelegramConfig(BaseModel):
    chat_id: str = Field(
        min_length=1,
        title="Chat",
        description="Destino: `@canal`, `@usuario` o el id numérico.",
        json_schema_extra={"ui": {"placeholder": "@mi_canal"}},
    )
    text_field: str = Field(
        default="text",
        min_length=1,
        title="Campo de texto",
        description="Qué campo del primer registro se envía.",
        json_schema_extra={"ui": {"placeholder": "text"}},
    )
    parse_mode: ParseMode | None = Field(
        default=None,
        title="Formato",
        description="Vacío = texto plano.",
        json_schema_extra={"ui": {"widget": "select"}},
    )


class TelegramNode(NodeBase):
    type = "telegram_send"
    label = "Telegram Send Message"
    external = True
    icon = "send"
    description = "Envía un campo del registro a un chat de Telegram."
    category = "integration"
    config = TelegramConfig
    # Lee el primer registro y lo manda: un error en el sobre no cambia qué hay
    # que enviar, y tragárselo sería peor que mandarlo.
    rejects_error_input = False

    def __init__(
        self,
        client: httpx.AsyncClient | None = None,
        token: str | None = None,
        base_url: str = "https://api.telegram.org",
    ) -> None:
        self.client = client
        self.token = token
        self.base_url = base_url.rstrip("/")

    async def run(
        self, context: NodeContext, envelope: NodeEnvelope
    ) -> NodeResult:
        token = self.token or os.getenv("TELEGRAM_BOT_TOKEN")
        if not token:
            return error_result(
                context, envelope, "telegram_not_configured", "Telegram is not configured"
            )
        settings = cast("dict[str, object]", context["config"])
        try:
            record = envelope["data"][0] if envelope["data"] else {}
            text = record.get(cast("str", settings["text_field"]))
            if not isinstance(text, str) or not text:
                return error_result(
                    context, envelope, "telegram_text_missing", "Telegram text is missing"
                )
            body: dict[str, object] = {
                "chat_id": cast("str", settings["chat_id"]),
                "text": text,
            }
            if settings["parse_mode"]:
                body["parse_mode"] = settings["parse_mode"]
            if self.client is None:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    response = await client.post(
                        f"{self.base_url}/bot{token}/sendMessage", json=body
                    )
            else:
                response = await self.client.post(
                    f"{self.base_url}/bot{token}/sendMessage", json=body
                )
            if response.status_code >= 300:
                return error_result(
                    context, envelope, "telegram_request_failed", "Telegram request failed"
                )
            raw_payload = response.json()
            if not isinstance(raw_payload, dict):
                return error_result(
                    context,
                    envelope,
                    "telegram_invalid_response",
                    "Telegram response is invalid",
                )
            payload = cast("JsonObject", raw_payload)
            if not payload.get("ok"):
                return error_result(
                    context, envelope, "telegram_request_failed", "Telegram request failed"
                )
            return success(NodeEnvelope(data=[payload], error=envelope["error"]))
        except (ValueError, httpx.HTTPError, OSError):
            return error_result(
                context, envelope, "telegram_request_failed", "Telegram request failed"
            )


NODE = TelegramNode()
register_node(NODE.type, NODE, NODE.definition(), replace=True)

__all__ = ["NODE", "ParseMode", "TelegramConfig", "TelegramNode"]
