from typing import List, Any
from pydantic import BaseModel, ConfigDict


class RQMetaUsers(BaseModel):
    """Request schema for creating/updating meta"""
    key: str
    value: str
    ref_user: int | str


class RSMetaUsers(BaseModel):
    """Response schema for meta"""
    key: str
    value: str


class MetaUsersRead(BaseModel):
    """Schema plano del ORM MetaUsers — seguro tras cerrar la sesión.

    (regla #4: los repositorios/servicios nunca escapan modelos ORM;
     un objeto detached+expirado lanza DetachedInstanceError al leerlo).
    """

    model_config = ConfigDict(from_attributes=True)

    key: str
    value: str | None = None
    ref_user: int | str | None = None
    ref_user: Any 


class RSMetaUsersList(BaseModel):
    """Response schema for list of metas"""
    data: list[RSMetaUsers] | List = []
    total: int = 0
    page: int | None = 0
    page_size: int | None = 0
    total_pages: int | None = 0
    has_next: bool | None = False
    has_prev: bool | None = False
    next_page: int | None = 0
    prev_page: int | None = 0
