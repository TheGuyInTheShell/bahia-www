"""Resultados y propagación de errores del runtime."""

from __future__ import annotations

from src.addons.automations.domain.types import ErrorType, NodeEnvelope
from src.addons.automations.runtime.contracts import NodeContext, NodeResult


def success(
    envelope: NodeEnvelope,
    selected_ports: list[str] | None = None,
    handled: bool = False,
) -> NodeResult:
    return NodeResult(
        envelope=envelope,
        selected_ports=selected_ports if selected_ports is not None else ["output"],
        error_type=None,
        handled=handled,
    )


def error_result(
    context: NodeContext,
    envelope: NodeEnvelope,
    code: str,
    safe_message: str,
    error_type: ErrorType = "node",
) -> NodeResult:
    failed = NodeEnvelope(data=list(envelope["data"]), error=safe_message or code)
    allowed = "error" in context["allowed_ports"]
    return NodeResult(
        envelope=failed,
        selected_ports=["error"] if allowed else [],
        error_type=error_type,
        handled=allowed,
    )


__all__ = ["error_result", "success"]
