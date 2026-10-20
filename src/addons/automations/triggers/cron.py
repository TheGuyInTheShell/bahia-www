"""Trigger Cron: arranca por calendario, vía el `CronProvider` de core."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any, Literal, cast

from pydantic import BaseModel, Field

from core.lib.base.cron_provider import CronProvider
from src.addons.automations.domain.types import JsonObject
from src.addons.automations.runtime.contracts import PublishedVersion
from src.addons.automations.runtime.registry import register_trigger
from src.addons.automations.triggers.base import TriggerBase

Schedule = Literal["cron", "date", "interval"]


class CronTriggerConfig(BaseModel):
    trigger: Schedule = Field(
        default="cron",
        title="Tipo de agenda",
        description="`cron` por expresión, `date` para una fecha fija, `interval` cada N.",
        json_schema_extra={"ui": {"widget": "select"}},
    )
    trigger_kwargs: dict[str, object] = Field(
        default_factory=dict,
        title="Argumentos",
        description="Los que recibe la agenda: `minute`, `hour`, `seconds`…",
        json_schema_extra={
            "ui": {"widget": "json"},
            "examples": [
                {"minute": "*/5"},
                {"hour": 9, "minute": 30},
                {"seconds": 30},
            ],
        },
    )
    timezone: str | None = Field(
        default=None,
        title="Zona horaria",
        description="Vacío = la del servidor.",
        json_schema_extra={"ui": {"placeholder": "America/Caracas"}},
    )


class CronTrigger(TriggerBase):
    type = "cron"
    label = "Cron"

    icon = "clock"
    description = "Se dispara por calendario. Solo en live: un borrador no se agenda."
    config = CronTriggerConfig
    key_fields = ("scheduled_at", "timestamp", "event_id", "id")

    def __init__(
        self,
        provider: CronProvider | None = None,
        trigger: str = "cron",
        trigger_kwargs: dict[str, object] | None = None,
        on_event: Callable[[JsonObject], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__()
        self.provider = provider
        self.trigger = trigger
        self.trigger_kwargs = trigger_kwargs or {}
        self.on_event = on_event

    async def subscribe(self, version: PublishedVersion) -> None:
        await super().subscribe(version)
        if self.provider is None or self.on_event is None:
            return
        config = version.get("config", {})
        trigger = config.get("trigger", self.trigger)
        trigger_kwargs = config.get("trigger_kwargs", self.trigger_kwargs)
        if not isinstance(trigger, str) or trigger not in {"cron", "date", "interval"}:
            trigger = self.trigger
        if not isinstance(trigger_kwargs, dict):
            trigger_kwargs = self.trigger_kwargs
        else:
            trigger_kwargs = dict(trigger_kwargs)
        timezone = config.get("timezone")
        if isinstance(timezone, str) and timezone and "timezone" not in trigger_kwargs:
            trigger_kwargs["timezone"] = timezone
        owner_id = version.get("owner_id")
        node_id = version.get("node_id")
        job_suffix = f":{node_id}" if node_id else ""
        self.provider.add_job(
            partial(self._emit, owner_id),
            trigger,
            job_id=f"automation:{version['automation_id']}:{version['version_id']}{job_suffix}",
            name=f"automation:{version['automation_id']}",
            **cast("dict[str, Any]", trigger_kwargs),
        )

    async def unsubscribe(self, version: PublishedVersion) -> None:
        await super().unsubscribe(version)
        if self.provider is not None:
            node_id = version.get("node_id")
            job_suffix = f":{node_id}" if node_id else ""
            self.provider.remove_job(
                f"automation:{version['automation_id']}:{version['version_id']}{job_suffix}"
            )

    async def _emit(self, owner_id: int | None = None) -> None:
        if self.on_event is not None:
            event: JsonObject = {"trigger": "cron"}
            if owner_id is not None:
                event["user_id"] = owner_id
            await self.on_event(event)

TRIGGER = CronTrigger()
register_trigger(TRIGGER.type, TRIGGER, TRIGGER.definition())

__all__ = ["CronTrigger", "CronTriggerConfig", "Schedule", "TRIGGER"]
