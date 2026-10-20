"""Trigger Chat: un mensaje entrante inicia el flujo."""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.addons.automations.runtime.registry import register_trigger
from src.addons.automations.triggers.base import TriggerBase


class ChatTriggerConfig(BaseModel):
    event_key_field: str = Field(
        default="message_id",
        min_length=1,
        title="Campo de idempotencia",
        description="Normalmente el id del mensaje, para no reejecutar el mismo.",
        json_schema_extra={"ui": {"placeholder": "message_id"}},
    )


class ChatTrigger(TriggerBase):
    type = "chat"
    label = "Chat"
    icon = "message-circle"
    description = "Arranca con un mensaje de chat autorizado."
    config = ChatTriggerConfig
    key_fields = ("message_id", "event_id", "id")



TRIGGER = ChatTrigger()
register_trigger(TRIGGER.type, TRIGGER, TRIGGER.definition())

__all__ = ["ChatTrigger", "ChatTriggerConfig", "TRIGGER"]
