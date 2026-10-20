"""Construcción de claves durables de idempotencia."""

from __future__ import annotations

from src.addons.automations.domain.types import ExecutionMode


def build_event_key(
    mode: ExecutionMode,
    automation_id: int,
    version_id: int,
    trigger_id: str,
    event_key: str,
) -> str:
    return f"{mode}:{automation_id}:{version_id}:{trigger_id}:{event_key}"


__all__ = ["build_event_key"]
