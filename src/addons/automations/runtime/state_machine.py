"""Transiciones de estado de ejecuciones y nodos."""

from __future__ import annotations

from collections.abc import Mapping

from src.addons.automations.domain.types import ExecutionStatus, NodeStatus


class InvalidStateTransition(ValueError):
    def __init__(self, current: str, target: str) -> None:
        self.current = current
        self.target = target
        super().__init__(f"invalid_state_transition: {current} -> {target}")


_EXECUTION_TRANSITIONS: Mapping[ExecutionStatus, frozenset[ExecutionStatus]] = {
    "queued": frozenset({"running", "cancelled", "failed"}),
    "running": frozenset(
        {"waiting", "retrying", "completed", "completed_with_errors", "failed", "cancelled"}
    ),
    "waiting": frozenset({"running", "retrying", "failed", "cancelled"}),
    "retrying": frozenset({"running", "failed", "cancelled"}),
    "completed": frozenset(),
    "completed_with_errors": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
}

_NODE_TRANSITIONS: Mapping[NodeStatus, frozenset[NodeStatus]] = {
    "pending": frozenset({"running", "skipped", "failed"}),
    "running": frozenset(
        {"waiting", "retrying", "completed", "completed_with_errors", "failed"}
    ),
    "waiting": frozenset({"running", "retrying", "failed", "skipped"}),
    "retrying": frozenset({"running", "failed"}),
    "completed": frozenset(),
    "completed_with_errors": frozenset(),
    "failed": frozenset(),
    "skipped": frozenset(),
}


class ExecutionStateMachine:
    transitions = _EXECUTION_TRANSITIONS

    def can_transition(self, current: ExecutionStatus, target: ExecutionStatus) -> bool:
        return target in self.transitions[current]

    def transition(self, current: ExecutionStatus, target: ExecutionStatus) -> ExecutionStatus:
        if not self.can_transition(current, target):
            raise InvalidStateTransition(current, target)
        return target

    def is_terminal(self, status: ExecutionStatus) -> bool:
        return not self.transitions[status]


class NodeStateMachine:
    transitions = _NODE_TRANSITIONS

    def can_transition(self, current: NodeStatus, target: NodeStatus) -> bool:
        return target in self.transitions[current]

    def transition(self, current: NodeStatus, target: NodeStatus) -> NodeStatus:
        if not self.can_transition(current, target):
            raise InvalidStateTransition(current, target)
        return target

    def is_terminal(self, status: NodeStatus) -> bool:
        return not self.transitions[status]


__all__ = [
    "ExecutionStateMachine",
    "InvalidStateTransition",
    "NodeStateMachine",
]
