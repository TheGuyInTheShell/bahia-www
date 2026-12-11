from pydantic import BaseModel, Field

from ..area.schemas import KnowledgeAreaRead


class RoleKnowledgeAreas(BaseModel):
    role_id: int
    areas: list[KnowledgeAreaRead] = Field(default_factory=list)
    assigned_area_ids: list[int] = Field(default_factory=list)


class RoleKnowledgeAreasUpdate(BaseModel):
    area_ids: list[int] = Field(default_factory=list)
