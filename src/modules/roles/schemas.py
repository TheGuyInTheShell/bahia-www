from datetime import datetime
from typing import List

from pydantic import BaseModel


class RQRole(BaseModel):
    name: str
    description: str
    level: int


class RSRole(BaseModel):
    id: int
    uid: str
    name: str
    description: str
    level: int
    disabled: bool = False


class RSRoleList(BaseModel):
    data: list[RSRole] | List = []
    total: int = 0
    page: int = 0
    page_size: int = 0
    total_pages: int = 0
    has_next: bool = False
    has_prev: bool = False
    next_page: int = 0
    prev_page: int = 0


class RSRoleWithStats(BaseModel):
    id: int
    uid: str
    name: str
    description: str
    level: int
    disabled: bool
    permissions_count: int
    users_count: int


class RQUpdateRole(BaseModel):
    name: str | None = None
    description: str | None = None
    level: int | None = None
    disabled: bool | None = None


class RSRoleWithStatsListPaginated(BaseModel):
    data: list[RSRoleWithStats] = []
    total: int = 0
    page: int = 0
    page_size: int = 0
    total_pages: int = 0
    has_next: bool = False
    has_prev: bool = False
