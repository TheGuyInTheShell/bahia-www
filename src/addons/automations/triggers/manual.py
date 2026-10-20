"""Trigger Manual: una ejecución explícita, normalmente desde la UI."""

from __future__ import annotations

from pydantic import BaseModel, Field

from src.addons.automations.runtime.registry import register_trigger
from src.addons.automations.triggers.base import TriggerBase


class ManualTriggerConfig(BaseModel):
    event_key_field: str = Field(
        default="event_id",
        min_length=1,
        title="Campo de idempotencia",
        description="Campo del evento que se usa como clave. Si no viene, se hashea el evento.",
        json_schema_extra={"ui": {"placeholder": "event_id"}},
    )


class ManualTrigger(TriggerBase):
    type = "manual"
    label = "Manual"
    icon = "play"
    description = "Se dispara a mano desde la UI. Es el que usa el botón Probar."
    config = ManualTriggerConfig
    key_fields = ("event_id", "id")



TRIGGER = ManualTrigger()
register_trigger(TRIGGER.type, TRIGGER, TRIGGER.definition())

__all__ = ["ManualTrigger", "ManualTriggerConfig", "TRIGGER"]
