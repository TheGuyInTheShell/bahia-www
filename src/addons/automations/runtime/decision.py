"""Nodo Decision: first-match sobre reglas ordenadas (spec 020, decision-node.md).

Solo lee el envelope `data`. Sin coincidencia y sin `else` → `None`
(la rama termina `skipped`, no es error). Una condición inválida lanza
`ValueError("node_error: ...")` → error_type=node en el engine.
"""

from __future__ import annotations

import re
from typing import TypedDict

from src.addons.automations.domain.types import JsonObject

_RULE_RE = re.compile(
    r"^data\[0\]\.(?P<field>[A-Za-z_][A-Za-z0-9_]*)\s*(?P<op>>=|<=|==|!=|>|<)\s*(?P<raw>-?\d+(?:\.\d+)?)$"
)


class DecisionRule(TypedDict):
    when: str
    port: str


def _resolve(inputs: list[JsonObject], field: str) -> float | None:
    if not inputs or not isinstance(inputs[0], dict):
        return None
    value = inputs[0].get(field)
    return value if isinstance(value, (int, float)) else None


def evaluate_rule(when: str, inputs: list[JsonObject]) -> bool:
    """Evalúa `data[0].<field> <op> <number>`. Sintaxis mínima del replay contract."""
    match = _RULE_RE.match(when.strip())
    if match is None:
        raise ValueError(f"node_error: unsupported condition {when!r}")
    value = _resolve(inputs, match.group("field"))
    if value is None:
        return False
    target = float(match.group("raw"))
    op = match.group("op")
    return {
        ">": value > target,
        ">=": value >= target,
        "<": value < target,
        "<=": value <= target,
        "==": value == target,
        "!=": value != target,
    }[op]


def select_port(rules: list[DecisionRule], inputs: list[JsonObject], else_port: str | None = None) -> str | None:
    """Primera regla que coincide; `else_port` opcional; `None` si no hay match."""
    for rule in rules:
        if evaluate_rule(rule["when"], inputs):
            return rule["port"]
    return else_port


__all__ = ["DecisionRule", "evaluate_rule", "select_port"]
