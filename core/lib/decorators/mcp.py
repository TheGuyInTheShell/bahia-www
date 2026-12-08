"""Declarative MCP components."""

from dataclasses import dataclass
from typing import Any, Callable, TypeVar

F = TypeVar("F", bound=Callable[..., Any])


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    handler_name: str


def Tool(*, name: str, description: str = "") -> Callable[[F], F]:
    """Mark a method as a tool exposed by an ``MCP`` controller."""

    def decorator(func: F) -> F:
        setattr(func, "__mcp_tool__", ToolDefinition(name, description, func.__name__))
        return func

    return decorator
