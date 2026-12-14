"""Typed MCP result contracts for Workspace tools."""

from typing import Any, Literal, TypedDict


class WorkspaceListResult(TypedDict):
    status: Literal["ok"]
    workspaces: list[dict[str, Any]]


class ActorListResult(TypedDict):
    status: Literal["ok"]
    actors: list[dict[str, Any]]


class ActorResult(TypedDict):
    status: Literal["ok"]
    actor: dict[str, Any]


class WorkspaceSessionListResult(TypedDict):
    status: Literal["ok"]
    sessions: list[dict[str, Any]]


class WorkspaceSessionOpenResult(TypedDict):
    status: Literal["ok"]
    session: dict[str, Any]


class WorkspaceRecipientsResult(TypedDict):
    status: Literal["ok"]
    recipients: list[dict[str, Any]]


class WorkspaceMessagesResult(TypedDict):
    status: Literal["ok"]
    items: list[dict[str, Any]]
    next_cursor: str | None


class WorkspaceMessageSendResult(TypedDict):
    status: Literal["ok"]
    message: dict[str, Any]
