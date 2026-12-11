"""Catálogo de áreas de Knowledge.

El catálogo deriva de carpetas con ``index.md``. Crear un área exige
validar categoría y slug, crear la carpeta y registrar la fila.
"""

from typing import cast
from unittest.mock import AsyncMock

import pytest

from src.modules.knowledge.area.folders import KnowledgeAreaFolderService
from src.modules.knowledge.area.repository import KnowledgeAreaRepository
from src.modules.knowledge.area.schemas import (
    KnowledgeAreaRead,
    KnowledgeAreaWrite,
)
from src.modules.knowledge.area.services import KnowledgeAreaService


class FakeAreaRepository:
    def __init__(self, existing=None, areas=None):
        self.existing = existing
        self.areas = areas or []
        self.created = None

    async def list_areas(self, category=None, db=None):
        return [
            area for area in self.areas if category is None or area.category == category
        ]

    async def get_area_by_slug(self, category, slug, db=None):
        return self.existing

    async def create_area(self, category, slug, title, description, index_path, db=None):
        self.created = {
            "category": category,
            "slug": slug,
            "title": title,
            "description": description,
            "index_path": index_path,
        }
        return KnowledgeAreaRead(
            id=1,
            category=category,
            slug=slug,
            title=title,
            description=description,
            index_path=index_path,
            status="active",
        )


class FakeFolderService:
    def __init__(self):
        self.created = None

    async def create_area_folder(
        self, category, slug, title, description, user_id=0, db=None
    ):
        self.created = (category, slug, title, description, user_id)
        return (f"{category}/{slug}/index.md", title, description), None


def build_service(repository=None, folders=None) -> KnowledgeAreaService:
    service = KnowledgeAreaService()
    service.KnowledgeAreaRepository = cast(
        KnowledgeAreaRepository, repository or FakeAreaRepository()
    )
    service.KnowledgeAreaFolderService = cast(
        KnowledgeAreaFolderService, folders or FakeFolderService()
    )
    return service


class TestAreaCreation:
    @pytest.mark.asyncio
    async def test_creating_an_area_writes_the_folder_before_the_row(self):
        repository = FakeAreaRepository()
        folders = FakeFolderService()
        service = build_service(repository, folders)

        area, error = await service.create_area(
            KnowledgeAreaWrite(
                category="definitions",
                slug="sistemas",
                title="Sistemas",
                description="Conceptos de sistemas.",
            ),
            user_id=7,
            db=AsyncMock(),
        )

        assert error is None
        assert folders.created == (
            "definitions",
            "sistemas",
            "Sistemas",
            "Conceptos de sistemas.",
            7,
        )
        assert repository.created is not None
        assert repository.created["category"] == "definitions"
        assert repository.created["index_path"] == "definitions/sistemas/index.md"
        assert area is not None
        assert area.category == "definitions"

    @pytest.mark.asyncio
    async def test_catalog_uses_metadata_from_an_existing_index(self):
        repository = FakeAreaRepository()

        class ExistingFolderService(FakeFolderService):
            async def create_area_folder(
                self, category, slug, title, description, user_id=0, db=None
            ):
                return (
                    f"{category}/{slug}/index.md",
                    "Título canónico",
                    "Descripción canónica.",
                ), None

        service = build_service(repository, ExistingFolderService())

        area, error = await service.create_area(
            KnowledgeAreaWrite(
                category="artifacts",
                slug="sistemas",
                title="Título enviado",
                description="Descripción enviada.",
            ),
            user_id=7,
            db=AsyncMock(),
        )

        assert error is None and area is not None
        assert repository.created == {
            "category": "artifacts",
            "slug": "sistemas",
            "title": "Título canónico",
            "description": "Descripción canónica.",
            "index_path": "artifacts/sistemas/index.md",
        }


class TestKnowledgeContext:
    @pytest.mark.asyncio
    async def test_context_version_tracks_area_content_not_database_ids(self):
        def area(area_id: int, description: str):
            return KnowledgeAreaRead(
                id=area_id,
                category="definitions",
                slug="sistemas",
                title="Sistemas",
                description=description,
                index_path="definitions/sistemas/index.md",
                status="active",
            )

        first = build_service(FakeAreaRepository(areas=[area(1, "Conceptos.")]))
        same_content = build_service(
            FakeAreaRepository(areas=[area(999, "Conceptos.")])
        )
        changed_content = build_service(
            FakeAreaRepository(areas=[area(1, "Arquitectura.")])
        )

        context_a, error_a = await first.get_context(db=AsyncMock())
        context_b, error_b = await same_content.get_context(db=AsyncMock())
        context_c, error_c = await changed_content.get_context(db=AsyncMock())
        changed_access, error_d = await first.get_context(
            access_version="sha256:changed", db=AsyncMock()
        )

        assert error_a is error_b is error_c is error_d is None
        assert (
            context_a is not None
            and context_b is not None
            and context_c is not None
            and changed_access is not None
        )
        assert context_a.version == context_b.version
        assert context_a.version != context_c.version
        assert context_a.version != changed_access.version

    @pytest.mark.asyncio
    async def test_context_only_includes_authorized_category_area_pairs(self):
        first = KnowledgeAreaRead(
            id=1,
            category="definitions",
            slug="systems",
            title="Systems",
            description="",
            index_path="definitions/systems/index.md",
            status="active",
        )
        second = KnowledgeAreaRead(
            id=2,
            category="reports",
            slug="marketing",
            title="Marketing",
            description="",
            index_path="reports/marketing/index.md",
            status="active",
        )
        service = build_service(FakeAreaRepository(areas=[first, second]))

        context, error = await service.get_context(
            allowed_areas={("definitions", "systems")},
            db=AsyncMock(),
        )

        assert error is None and context is not None
        assert [(area.category, area.slug) for area in context.areas] == [
            ("definitions", "systems")
        ]

    @pytest.mark.asyncio
    async def test_an_unknown_category_is_rejected_before_writing(self):
        repository = FakeAreaRepository()
        folders = FakeFolderService()
        service = build_service(repository, folders)

        _area, error = await service.create_area(
            KnowledgeAreaWrite(
                category="invented",
                slug="sistemas",
                title="Sistemas",
                description="",
            ),
            user_id=7,
            db=AsyncMock(),
        )

        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert folders.created is None
        assert repository.created is None

    @pytest.mark.asyncio
    async def test_shared_cannot_be_created_as_a_normal_area(self):
        service = build_service()

        _area, error = await service.create_area(
            KnowledgeAreaWrite(
                category="definitions",
                slug="shared",
                title="Compartido",
                description="",
            ),
            user_id=7,
            db=AsyncMock(),
        )

        assert error is not None
        assert error.code == "VALIDATION_FAILED"


class BulkAreaRepository(FakeAreaRepository):
    def __init__(self, existing_categories=()):
        super().__init__()
        self.existing_categories = set(existing_categories)
        self.created_categories = []

    async def get_area_by_slug(self, category, slug, db=None):
        return object() if category in self.existing_categories else None

    async def create_area(self, category, slug, title, description, index_path, db=None):
        self.created_categories.append(category)
        return KnowledgeAreaRead(
            id=1,
            category=category,
            slug=slug,
            title=title,
            description=description,
            index_path=index_path,
            status="active",
        )


class TestAreaBulkCreation:
    @pytest.mark.asyncio
    async def test_creating_in_all_categories_skips_the_ones_that_already_exist(self):
        repository = BulkAreaRepository(existing_categories={"jobs"})
        service = build_service(repository)

        result, error = await service.create_area_in_all_categories(
            KnowledgeAreaWrite(
                category="definitions",
                slug="sistemas",
                title="Sistemas",
                description="Conceptos de sistemas.",
            ),
            user_id=7,
            db=AsyncMock(),
        )

        assert error is None
        assert repository.created_categories == [
            "definitions",
            "workflows",
            "reports",
            "decisions",
            "artifacts",
        ]
        assert result.skipped == ["jobs"]
        assert result.failed == {}

    @pytest.mark.asyncio
    async def test_an_invalid_slug_is_rejected_before_writing_any_category(self):
        repository = BulkAreaRepository()
        service = build_service(repository)

        _result, error = await service.create_area_in_all_categories(
            KnowledgeAreaWrite(
                category="definitions",
                slug="shared",
                title="Compartido",
                description="",
            ),
            user_id=7,
            db=AsyncMock(),
        )

        assert error is not None
        assert error.code == "VALIDATION_FAILED"
        assert repository.created_categories == []
