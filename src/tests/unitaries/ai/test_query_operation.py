"""Consulta operativa explícita: catálogo, selección y límites.

El selector solo puede devolver IDs del catálogo autorizado; el backend
aplica los topes y una aclaración no ejecuta ninguna búsqueda.
"""

import pytest

from src.modules.ai.operations.services import QueryOperationService
from src.modules.ai.providers.contracts import (
    AuthorizedDestination,
    DestinationSelection,
)
from src.modules.documents.search.schemas import SearchHit


def catalog(scope="knowledge", workspace_id=None):
    return [
        AuthorizedDestination(
            id=f"{scope}:decisions:sistemas",
            scope=scope,
            repo_ref="knowledge" if scope == "knowledge" else "workspace/equipo",
            workspace_id=workspace_id,
            category="decisions",
            area="sistemas",
            description="Decisiones de sistemas.",
        ),
        AuthorizedDestination(
            id=f"{scope}:reports:ventas",
            scope=scope,
            repo_ref="knowledge" if scope == "knowledge" else "workspace/equipo",
            workspace_id=workspace_id,
            category="reports",
            area="ventas",
            description="Informes comerciales.",
        ),
    ]


class FakeSelector:
    def __init__(self, selection):
        self.selection = selection
        self.received = None

    async def select_destinations(self, input):
        self.received = input
        return self.selection


class FakeKnowledgeSearch:
    def __init__(self):
        self.calls = []

    async def search(self, query, area=None, limit=10, db=None):
        self.calls.append((query, area))
        return [
            SearchHit(
                reference=f"doc:{area}",
                path=f"decisions/{area}/local.md",
                commit="c" * 40,
                excerpt="fragmento",
                score=1.0,
                source_kind="document",
            )
        ], None


class FakeWorkspaceSearch:
    def __init__(self):
        self.calls = []

    async def search(self, workspace_id, user_id, query, area=None, limit=10, db=None):
        self.calls.append((workspace_id, user_id, query, area))
        return (
            [
                SearchHit(
                    reference=f"commit:workspace:{workspace_id}",
                    path="commit",
                    commit="d" * 40,
                    excerpt="fragmento",
                    score=1.0,
                    source_kind="commit_diff",
                    workspace_id=workspace_id,
                )
            ],
            None,
        )


class FakeSynthesis:
    def __init__(self):
        self.received = None

    async def generate(self, input):
        from src.modules.ai.providers.contracts import SynthesisResult

        self.received = input
        first = input.context[0].reference if input.context else "none"
        return SynthesisResult(
            text=f"<result>{first}</result> Respuesta.",
            citations=(first,),
            model="test",
            language=input.language,
        )


def build(selector, search, synthesis=None, workspace_id=None):
    return QueryOperationService(
        selector=selector,
        knowledge_search=search if workspace_id is None else None,
        workspace_search=search if workspace_id is not None else None,
        synthesis=synthesis or FakeSynthesis(),
        catalog=lambda user_id, workspace_id, db: _catalog(workspace_id),
    )


async def _catalog(workspace_id):
    if workspace_id is None:
        return catalog(), None
    return catalog("workspace", workspace_id), None


@pytest.mark.asyncio
async def test_selector_only_sees_authorized_destinations():
    selector = FakeSelector(DestinationSelection(("knowledge:decisions:sistemas",), 1.0))
    search = FakeKnowledgeSearch()
    service = build(selector, search)

    await service.execute(user_id=1, instruction="consulta", operation_id="op-1")

    assert [d.id for d in selector.received.destinations] == [
        "knowledge:decisions:sistemas",
        "knowledge:reports:ventas",
    ]


@pytest.mark.asyncio
async def test_multiple_valid_ids_are_searched_once_each():
    selector = FakeSelector(
        DestinationSelection(
            ("knowledge:decisions:sistemas", "knowledge:reports:ventas"), 0.9
        )
    )
    search = FakeKnowledgeSearch()
    service = build(selector, search)

    result, error = await service.execute(
        user_id=1, instruction="consulta", operation_id="op-1"
    )

    assert error is None
    assert result.status == "completed"
    assert search.calls == [("consulta", "sistemas"), ("consulta", "ventas")]
    assert {destination.id for destination in result.destinations} == {
        "knowledge:decisions:sistemas",
        "knowledge:reports:ventas",
    }


@pytest.mark.asyncio
async def test_an_invented_id_is_rejected_without_searching():
    selector = FakeSelector(DestinationSelection(("knowledge:invented:area",), 1.0))
    search = FakeKnowledgeSearch()
    service = build(selector, search)

    result, error = await service.execute(
        user_id=1, instruction="consulta", operation_id="op-1"
    )

    assert error is None
    assert result.status == "needs_clarification"
    assert search.calls == []


@pytest.mark.asyncio
async def test_low_confidence_asks_for_clarification_without_tools():
    selector = FakeSelector(
        DestinationSelection(("knowledge:decisions:sistemas",), 0.2, "¿Qué área?")
    )
    search = FakeKnowledgeSearch()
    service = build(selector, search)

    result, error = await service.execute(
        user_id=1, instruction="consulta", operation_id="op-1"
    )

    assert error is None
    assert result.status == "needs_clarification"
    assert result.clarification == "¿Qué área?"
    assert search.calls == []


@pytest.mark.asyncio
async def test_backend_caps_destinations_and_results(monkeypatch):
    from core.config.settings import settings

    monkeypatch.setattr(settings, "MAX_QUERY_DESTINATIONS", 1)
    monkeypatch.setattr(settings, "MAX_QUERY_RESULTS", 1)
    selector = FakeSelector(
        DestinationSelection(
            ("knowledge:decisions:sistemas", "knowledge:reports:ventas"), 0.9
        )
    )
    search = FakeKnowledgeSearch()
    service = build(selector, search)

    result, error = await service.execute(
        user_id=1, instruction="consulta", operation_id="op-1"
    )

    assert error is None
    assert len(result.destinations) == 1
    assert len(result.hits) <= 1
    assert len(search.calls) == 1


@pytest.mark.asyncio
async def test_workspace_query_uses_the_same_service_with_workspace_scope():
    selector = FakeSelector(DestinationSelection(("workspace:decisions:sistemas",), 1.0))
    search = FakeWorkspaceSearch()
    service = build(selector, search, workspace_id=7)

    result, error = await service.execute(
        user_id=3, instruction="consulta", workspace_id=7, operation_id="op-1"
    )

    assert error is None
    assert result.status == "completed"
    assert search.calls == [(7, 3, "consulta", "sistemas")]
    assert "workspace:decisions:sistemas" in selector.received.destinations[0].id


@pytest.mark.asyncio
async def test_an_empty_instruction_does_not_search():
    selector = FakeSelector(DestinationSelection((), 0.0))
    search = FakeKnowledgeSearch()
    service = build(selector, search)

    result, error = await service.execute(
        user_id=1, instruction="  ", operation_id="op-1"
    )

    assert error is None
    assert result.status == "needs_clarification"
    assert search.calls == []
