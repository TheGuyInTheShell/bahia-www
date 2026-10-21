"""Schemas de la app bahía.

Los schemas de la API viven aquí; los de dominio, en su módulo. Lo que la
API publica es una vista de solo lectura, no el modelo ORM.
"""

from datetime import datetime

from pydantic import BaseModel, Field


class WorkspaceOverview(BaseModel):
    """Workspace con su actividad agregada."""

    id: int
    uid: str
    slug: str
    title: str
    description: str
    visibility: str
    access_mode: str
    status: str
    owner_user_id: int
    repo_ref: str
    member_count: int
    session_count: int
    created_at: datetime | None = None


class WorkspacePage(BaseModel):
    items: list[WorkspaceOverview]
    total: int
    limit: int
    offset: int


class SessionOverview(BaseModel):
    """Sesión abierta con su Actor y su workspace."""

    session_id: int
    user_id: int
    workspace_id: int
    workspace_title: str
    workspace_slug: str
    actor_profile_id: int | None = None
    actor_title: str | None = None
    actor_knowledge: str | None = None
    kind: str
    status: str
    created_at: datetime | None = None
    user_username: str | None = None
    user_full_name: str | None = None
    user_role: str | None = None


class SessionPage(BaseModel):
    items: list[SessionOverview]
    total: int
    limit: int
    offset: int


class BahiaOverview(BaseModel):
    """Cifras de la plataforma."""

    workspaces: int
    workspaces_by_status: dict[str, int]
    active_sessions: int
    users_with_actors: int
    commands: int
    commands_by_status: dict[str, int]
    documents: int


class FileEntry(BaseModel):
    """Documento Markdown del corpus."""

    path: str
    title: str
    size: int
    commit: str
    content_hash: str
    index_status: str


class FileTree(BaseModel):
    """Listado de documentos de un repositorio."""

    repo_ref: str
    scope: str
    workspace_id: int | None = None
    entries: list[FileEntry]


class FileContent(BaseModel):
    """Vista previa de un documento."""

    path: str
    content: str
    truncated: bool
    commit: str
    content_hash: str
    index_status: str


class CommitEntry(BaseModel):
    """Revisión de un documento."""

    commit: str
    short_commit: str
    author: str
    date: datetime | None = None
    message: str


class FileHistory(BaseModel):
    path: str
    entries: list[CommitEntry]


class FileDiff(BaseModel):
    path: str
    diff: str
    base_commit: str
    head_commit: str
