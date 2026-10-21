"""Schemas del módulo de Workspace."""

from datetime import datetime

from pydantic import BaseModel, Field


class WorkspaceCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    goals: str = ""
    visibility: str = "public"
    access_mode: str = "read"


class WorkspaceUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    goals: str | None = None
    visibility: str | None = None
    access_mode: str | None = None


class WorkspaceRead(BaseModel):
    id: int
    uid: str
    slug: str
    title: str
    description: str
    goals: str
    visibility: str
    access_mode: str
    owner_user_id: int
    status: str
    repo_ref: str
    created_at: datetime | None = None
    updated_at: datetime | None = None


class WorkspaceListItem(BaseModel):
    id: int
    uid: str
    slug: str
    title: str
    description: str
    visibility: str
    access_mode: str
    status: str
    owner_user_id: int
