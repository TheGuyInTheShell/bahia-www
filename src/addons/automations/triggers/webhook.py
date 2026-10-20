"""Trigger Webhook: un endpoint externo autenticado y con dedupe."""

from __future__ import annotations

from collections.abc import Callable

from pydantic import BaseModel, Field

from src.addons.automations.domain.types import JsonObject
from src.addons.automations.runtime.contracts import TriggerEnvelope
from src.addons.automations.runtime.registry import register_trigger
from src.addons.automations.triggers.base import (
    TriggerBase,
    TriggerNormalizationError,
    event_envelope,
    event_key,
)

SignatureValidator = Callable[[JsonObject], bool]
_SIGNATURE_VALIDATORS: dict[str, SignatureValidator] = {}


def register_signature_validator(name: str, validator: SignatureValidator) -> None:
    if not name:
        raise ValueError("signature_validator_invalid: name must be non-empty")
    _SIGNATURE_VALIDATORS[name] = validator


class WebhookTriggerConfig(BaseModel):
    event_key_field: str = Field(
        default="id",
        min_length=1,
        title="Campo de idempotencia",
        description="Un evento repetido con la misma clave no se ejecuta dos veces.",
        json_schema_extra={"ui": {"placeholder": "id"}},
    )
    signature_validator: str | None = Field(
        default=None,
        title="Validador de firma",
        description="Nombre del validador registrado que acepta el evento. Vacío = sin firma.",
        json_schema_extra={"ui": {"widget": "code", "rows": 3}},
    )


class WebhookTrigger(TriggerBase):
    type = "webhook"
    label = "Webhook"
    icon = "webhook"
    description = "Recibe eventos HTTP externos, opcionalmente firmados."
    config = WebhookTriggerConfig
    key_fields = ("id", "event_id")

    def __init__(
        self,
        signature_validator: Callable[[JsonObject], bool] | None = None,
    ) -> None:
        super().__init__()
        self.signature_validator = signature_validator

    async def normalize(
        self, event: JsonObject, config: JsonObject | None = None
    ) -> TriggerEnvelope:
        # Verify the signature before hashing: rejected events must not leave a
        # trace or consume an idempotency key.
        configured_validator = config.get("signature_validator") if config else None
        validator = self.signature_validator
        if isinstance(configured_validator, str) and configured_validator:
            validator = _SIGNATURE_VALIDATORS.get(configured_validator)
            if validator is None:
                raise TriggerNormalizationError(
                    "trigger_signature_invalid", "webhook signature validator is not registered"
                )
        if validator is not None and not validator(event):
            raise TriggerNormalizationError(
                "trigger_signature_invalid", "webhook signature rejected"
            )
        configured_field = config.get("event_key_field") if config else None
        fields = self.key_fields
        if isinstance(configured_field, str) and configured_field:
            fields = (configured_field,) + tuple(
                field for field in self.key_fields if field != configured_field
            )
        return TriggerEnvelope(
            event_key=event_key(event, fields),
            envelope=event_envelope(event),
        )


TRIGGER = WebhookTrigger()
register_trigger(TRIGGER.type, TRIGGER, TRIGGER.definition())

__all__ = [
    "TRIGGER",
    "SignatureValidator",
    "WebhookTrigger",
    "WebhookTriggerConfig",
    "register_signature_validator",
]
