"""Flujo E2E: commit, índice memo/diff y búsqueda con citas.

Usa un repositorio temporal, una base SQLite en memoria y un provider
determinista. No depende del corpus ni de la base local.
"""

import sqlite3
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from main import app

CONTENT = (
    "---\ntype: decision\ntitle: Local vector index\n"
    "description: Decision about the SQLite vector index and Git rebuild.\n---\n\n"
    "The vector index is stored in SQLite and rebuilt from Git.\n"
)


class DeterministicProvider:
    model_id = "test/model"
    model_version = "1"
    dimensions = 2

    def chunk(self, text, content_hash):
        parts = [text[index : index + 400] for index in range(0, len(text), 400)] or [""]
        return [(f"{content_hash[:8]}-{index}", part) for index, part in enumerate(parts)]

    async def embed(self, input):
        from src.modules.ai.providers.contracts import Vector, text_hash

        return [
            Vector(
                chunk_id=f"{input.content_hash[:8]}-{index}",
                chunk_text_hash=text_hash(text),
                values=(1.0, 0.0),
                model_id=self.model_id,
                model_version=self.model_version,
                dimensions=self.dimensions,
            )
            for index, text in enumerate(input.texts)
        ]

    def validate(self, vectors, expected):
        assert len(vectors) == expected


@pytest.fixture
def knowledge_api_client(tmp_path, monkeypatch):
    from core.config.settings import settings
    from core.database import get_async_db
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield
    from src.modules.documents.areas import area_index_content
    from src.modules.documents.commit_index.models import (
        CommitIndexEmbedding,
        CommitIndexRecord,
    )
    from src.modules.documents.git.schemas import CommitContext
    from src.modules.documents.git.services import GitService
    from src.modules.knowledge.commit.models import KnowledgeCommitOperation
    from src.modules.knowledge.document.models import KnowledgeDocumentRef
    from src.modules.knowledge.embedding.models import KnowledgeEmbedding
    from src.modules.options.models import Options
    from src.modules.users.services import UsersService

    provider = DeterministicProvider()
    repos = tmp_path / "repos"
    monkeypatch.setattr(settings, "WORKSPACE_REPOS_ROOT", repos)
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(settings, "KNOWLEDGE_REPO_REF", "knowledge")

    import src.modules.documents.index.services as index_module
    import src.modules.documents.commit_index.services as commit_module
    import src.modules.knowledge.search.planner as planner_module
    import src.modules.knowledge.search.services as search_module
    from core.lib.register.container import reset

    reset()

    from src.modules.ai.providers.contracts import (
        ResearchPlanningAction,
        ResearchPlanningResult,
    )

    class DeterministicResearchPlanner:
        """Plan sin modelo: elige destinos con términos en común."""

        async def plan_research(self, input):
            if input.memory:
                return ResearchPlanningResult()
            terms = {
                word.casefold().strip("¿?.,;:")
                for word in input.instruction.split()
            }
            selected = sorted(
                (
                    destination
                    for destination in input.destinations
                    if terms
                    & {
                        word.casefold()
                        for word in (
                            f"{destination.category} {destination.area} "
                            f"{destination.description}"
                        ).split()
                    }
                ),
                key=lambda destination: destination.id,
            ) or sorted(input.destinations, key=lambda destination: destination.id)
            return ResearchPlanningResult(
                actions=tuple(
                    ResearchPlanningAction(
                        destination.id, input.instruction
                    )
                    for destination in selected[: max(1, input.remaining_budget)]
                )
            )

    async def planner_factory(db=None, cache=None):
        return DeterministicResearchPlanner()

    monkeypatch.setattr(
        planner_module, "configured_research_planner_provider", planner_factory
    )

    for module in (index_module, commit_module):
        monkeypatch.setattr(
            module, "configured_embedding_provider", lambda *args, **kwargs: provider
        )

    async def semantic_provider(self):
        return provider

    monkeypatch.setattr(
        search_module.KnowledgeSearchService, "_semantic_provider", semantic_provider
    )

    from src.modules.ai.providers.contracts import ChoiceClassificationResult
    from src.modules.knowledge.commit.classifier import KnowledgeCommitClassifier

    async def classify_type(self, content, **kwargs):
        return ChoiceClassificationResult("decision", 0.95)

    async def classify_area(self, content, *, category, areas, **kwargs):
        return ChoiceClassificationResult("sistemas", 0.95)

    monkeypatch.setattr(KnowledgeCommitClassifier, "classify_type", classify_type)
    monkeypatch.setattr(KnowledgeCommitClassifier, "classify_area", classify_area)

    git = GitService(repos / "knowledge", repo_id="knowledge")
    git.ensure_repository()
    index_path = "decisions/sistemas/index.md"
    git.write_atomic(
        index_path,
        area_index_content(
            "decisions",
            "Sistemas",
            "Decisions about the vector index stored in SQLite and rebuilt from Git.",
        ),
    )
    git.commit(
        [index_path], "Seed area", CommitContext(user_id=1, user_label="Test")
    )

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'app.db'}")
    tables = (
        KnowledgeCommitOperation.__table__,
        KnowledgeDocumentRef.__table__,
        Options.__table__,
        KnowledgeEmbedding.__table__,
        CommitIndexRecord.__table__,
        CommitIndexEmbedding.__table__,
    )

    async def prepare_database():
        async with engine.begin() as connection:
            for table in tables:
                await connection.run_sync(cast(Table, table).create)

    import asyncio

    asyncio.run(prepare_database())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_db():
        async with session_factory() as session:
            yield session

    async def fake_current_user(self, token, db=None):
        return type("User", (), {"id": 1})(), None

    monkeypatch.setattr(UsersService, "get_current_user_api", fake_current_user)
    app.dependency_overrides[get_async_db] = override_db

    class AllowAll(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    contexts = ("Knowledge API", "Workspaces API")
    originals = {context: Shield._resolvers.get(context) for context in contexts}
    for context in contexts:
        Shield._resolvers[context] = AllowAll()

    with TestClient(app, client=("127.0.0.1", 50021), follow_redirects=True) as client:
        yield type(
            "KnowledgeApi",
            (),
            {
                "client": client,
                "git": git,
                "db_path": tmp_path / "app.db",
                "headers": {"Authorization": "Bearer test"},
            },
        )()

    for context, original in originals.items():
        if original:
            Shield._resolvers[context] = original
        else:
            Shield._resolvers.pop(context, None)
    app.dependency_overrides.pop(get_async_db, None)
    asyncio.run(engine.dispose())


def test_prepare_normalizes_and_reports_the_destination_without_writing(
    knowledge_api_client, monkeypatch
):
    from unittest.mock import AsyncMock

    from src.modules.ai.normalizer.services import (
        CommitNormalization,
        CommitNormalizerService,
    )

    monkeypatch.setattr(
        CommitNormalizerService,
        "normalize",
        AsyncMock(
            return_value=(
                CommitNormalization(
                    content=CONTENT, model="vendor/normalizer", applied=True
                ),
                None,
            )
        ),
    )
    client = knowledge_api_client.client
    head = knowledge_api_client.git.head_commit()

    response = client.post(
        "/api/v1/knowledge/commit",
        json={"content": "texto sin estructura", "operation_id": "prepare-1"},
        headers=knowledge_api_client.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert body["normalized"] is True
    assert body["model"] == "vendor/normalizer"
    assert body["area"] == "sistemas"
    assert body["content"] == CONTENT
    assert knowledge_api_client.git.head_commit() == head


def test_prepare_repairs_the_document_before_reporting_it(
    knowledge_api_client, monkeypatch
):
    from unittest.mock import AsyncMock

    from src.modules.ai.normalizer.services import (
        CommitNormalization,
        CommitNormalizerService,
    )

    normalize = AsyncMock(
        side_effect=[
            (
                CommitNormalization(
                    content="---\ntype: decision\ntitle: Local\n---\n\nCuerpo.",
                    model="vendor/normalizer",
                    applied=True,
                ),
                None,
            ),
            (
                CommitNormalization(
                    content=CONTENT, model="vendor/normalizer", applied=True
                ),
                None,
            ),
        ]
    )
    monkeypatch.setattr(CommitNormalizerService, "normalize", normalize)
    client = knowledge_api_client.client
    head = knowledge_api_client.git.head_commit()

    response = client.post(
        "/api/v1/knowledge/commit",
        json={"content": "texto sin estructura", "operation_id": "prepare-2"},
        headers=knowledge_api_client.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ready"
    assert body["content"] == CONTENT
    assert normalize.await_count == 2
    assert normalize.await_args is not None
    fields = [issue["field"] for issue in normalize.await_args.kwargs["issues"]]
    assert fields == ["description"]
    assert knowledge_api_client.git.head_commit() == head


def test_prepare_reports_detailed_okf_errors_after_three_attempts(
    knowledge_api_client, monkeypatch
):
    from unittest.mock import AsyncMock

    from src.modules.ai.normalizer.services import (
        CommitNormalization,
        CommitNormalizerService,
    )

    normalize = AsyncMock(
        return_value=(
            CommitNormalization(
                content="# Sin frontmatter\n", model="vendor/normalizer", applied=True
            ),
            None,
        )
    )
    monkeypatch.setattr(CommitNormalizerService, "normalize", normalize)
    client = knowledge_api_client.client
    head = knowledge_api_client.git.head_commit()

    response = client.post(
        "/api/v1/knowledge/commit",
        json={"content": "texto sin estructura", "operation_id": "prepare-3"},
        headers=knowledge_api_client.headers,
    )

    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_FAILED"
    assert error["details"]["attempts"] == 3
    assert error["details"]["validation_errors"] == [
        {
            "code": "okf_frontmatter_missing",
            "expected": "frontmatter delimited by ---",
        }
    ]
    assert normalize.await_count == 3
    assert knowledge_api_client.git.head_commit() == head


def test_prepare_asks_for_the_area_when_jev_is_not_certain(
    knowledge_api_client, monkeypatch
):
    from unittest.mock import AsyncMock

    from src.modules.ai.normalizer.services import (
        CommitNormalization,
        CommitNormalizerService,
    )
    from src.modules.ai.providers.contracts import ChoiceClassificationResult
    from src.modules.knowledge.commit.classifier import KnowledgeCommitClassifier

    async def unsure_area(self, content, *, category, areas, **kwargs):
        return ChoiceClassificationResult("sistemas", 0.2)

    monkeypatch.setattr(KnowledgeCommitClassifier, "classify_area", unsure_area)
    monkeypatch.setattr(
        CommitNormalizerService,
        "normalize",
        AsyncMock(
            return_value=(
                CommitNormalization(
                    content=CONTENT, model="vendor/normalizer", applied=True
                ),
                None,
            )
        ),
    )
    client = knowledge_api_client.client
    head = knowledge_api_client.git.head_commit()

    response = client.post(
        "/api/v1/knowledge/commit",
        json={"content": "texto sin estructura", "operation_id": "prepare-4"},
        headers=knowledge_api_client.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "needs_clarification"
    assert body["needs"] == "area"
    assert body["category"] == "decisions"
    assert body["area_confidence"] == 0.2
    assert [choice["area"] for choice in body["area_choices"]] == ["sistemas"]
    assert knowledge_api_client.git.head_commit() == head


def test_commit_memo_and_diff_are_searchable_and_citable(knowledge_api_client):
    client = knowledge_api_client.client
    prepared = client.post(
        "/api/v1/knowledge/commit",
        json={
            "content": CONTENT,
            "operation_id": "e2e-commit-index-1",
            "type": "decision",
            "area": "sistemas",
        },
        headers=knowledge_api_client.headers,
    )
    assert prepared.status_code == 200, prepared.text
    assert prepared.json()["status"] == "ready"
    commit = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "e2e-commit-index-1", "action": "approve"},
        headers=knowledge_api_client.headers,
    )
    assert commit.status_code == 200, commit.text
    body = commit.json()
    assert body["status"] == "committed"
    assert body["document_index_status"] == "ready"
    assert body["commit_artifact_status"] == "ready"
    search = client.post(
        "/api/v1/knowledge/search",
        json={"query": "decision", "limit": 10},
        headers=knowledge_api_client.headers,
    )
    assert search.status_code == 200, search.text
    hits = search.json()["hits"]
    assert {hit["source_kind"] for hit in hits} >= {"commit_memo", "commit_diff"}
    expected_prefix = f"commit:knowledge:knowledge:{body['commit']}:"
    assert any(hit["reference"].startswith(expected_prefix) for hit in hits)


def test_a_provider_failure_keeps_the_commit_and_marks_the_index_stale(
    knowledge_api_client, monkeypatch
):
    from src.modules.documents.commit_index.services import CommitIndexService

    class FailingProvider(DeterministicProvider):
        async def embed(self, input):
            raise RuntimeError("provider down")

    monkeypatch.setattr(
        "src.modules.documents.commit_index.services.configured_embedding_provider",
        lambda *args, **kwargs: FailingProvider(),
    )
    client = knowledge_api_client.client
    prepared = client.post(
        "/api/v1/knowledge/commit",
        json={
            "content": CONTENT.replace("Local vector index", "Stale index decision"),
            "operation_id": "e2e-commit-index-2",
            "type": "decision",
            "area": "sistemas",
        },
        headers=knowledge_api_client.headers,
    )
    assert prepared.status_code == 200, prepared.text
    commit = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "e2e-commit-index-2", "action": "approve"},
        headers=knowledge_api_client.headers,
    )

    assert commit.status_code == 200, commit.text
    body = commit.json()
    assert body["commit"]
    assert body["commit_artifact_status"] == "stale"


def test_search_accepts_the_whole_bubble_and_uses_the_refined_query(
    knowledge_api_client, monkeypatch
):
    from src.modules.documents.git.schemas import CommitContext
    from src.modules.knowledge.command import refiner as refiner_module

    git = knowledge_api_client.git
    path = "decisions/sistemas/vector.md"
    git.write_atomic(
        path,
        "---\ntype: decision\ntitle: Vector index\n"
        "description: Decision about the vector index.\n---\n\n"
        "The vector index is rebuilt from Git.\n",
    )
    git.commit(
        [path], "Seed vector decision", CommitContext(user_id=1, user_label="Test")
    )

    class FakeRefiner:
        async def refine(self, content, problem, *, locale="", operation_id=""):
            return "$[search]\n<query>vector</query>"

    async def factory(db=None, cache=None):
        return FakeRefiner()

    monkeypatch.setattr(
        refiner_module, "configured_command_refiner", factory
    )

    search = knowledge_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"content": "$[search] vector\nplot!"},
        headers=knowledge_api_client.headers,
    )

    assert search.status_code == 200, search.text
    body = search.json()
    assert body["clarification"] is None
    assert any(hit["path"] == path for hit in body["hits"])


DEFINITION_CONTENT = (
    "---\ntype: definition\ntitle: Local vector index definition\n"
    "description: Definition of the local vector index.\n---\n\n"
    "The local vector index is stored in SQLite.\n"
)


def _seed_definitions_area(git):
    from src.modules.documents.areas import area_index_content
    from src.modules.documents.git.schemas import CommitContext

    path = "definitions/sistemas/index.md"
    git.write_atomic(
        path,
        area_index_content(
            "definitions",
            "Sistemas",
            "Definitions about systems and storage.",
        ),
    )
    git.commit(
        [path], "Seed definitions area", CommitContext(user_id=1, user_label="Test")
    )


def _stub_perspective_drafts(monkeypatch, *, invalid_decision_area=False):
    from src.modules.ai.normalizer.services import (
        CommitNormalizerService,
        CommitPerspectiveDraft,
    )

    async def perspective_provider(self, db=None, cache=None):
        return object(), None

    async def draft_perspective(
        self,
        content,
        *,
        perspective,
        destinations,
        allowed_types,
        previous="",
        issues=(),
        locale="",
        evidence=(),
        prior=(),
        provider=None,
        db=None,
        cache=None,
    ):
        if perspective == "definition":
            return (
                CommitPerspectiveDraft(
                    content=DEFINITION_CONTENT,
                    document_type="definition",
                    category="definitions",
                    area="sistemas",
                    title="Local vector index definition",
                    model="test/model",
                ),
                None,
            )
        area = "todavia-inexistente" if invalid_decision_area else "sistemas"
        return (
            CommitPerspectiveDraft(
                content=CONTENT,
                document_type="decision",
                category="decisions",
                area=area,
                title="Local vector index decision",
                model="test/model",
            ),
            None,
        )

    monkeypatch.setattr(
        CommitNormalizerService, "perspective_provider", perspective_provider
    )
    monkeypatch.setattr(
        CommitNormalizerService, "draft_perspective", draft_perspective
    )


def _stub_rectifying_perspectives(monkeypatch):
    """Especialistas falsos: una definición rectifica y una decisión no.

    Registra el orden y el solapamiento de las llamadas para comprobar que el
    coordinador encadena los pasos y concede exactamente una ronda de
    rectificación por documento.
    """
    import asyncio

    from src.modules.ai.normalizer.services import (
        CommitNormalizerService,
        CommitPerspectiveDraft,
    )

    state: dict[str, Any] = {"calls": {}, "order": [], "in_flight": 0, "max_in_flight": 0}

    async def perspective_provider(self, db=None, cache=None):
        return object(), None

    async def draft_perspective(
        self,
        content,
        *,
        perspective,
        destinations,
        allowed_types,
        previous="",
        issues=(),
        locale="",
        evidence=(),
        prior=(),
        provider=None,
        db=None,
        cache=None,
    ):
        state["calls"][perspective] = state["calls"].get(perspective, 0) + 1
        state["order"].append(perspective)
        state["in_flight"] += 1
        state["max_in_flight"] = max(
            state["max_in_flight"], state["in_flight"]
        )
        try:
            await asyncio.sleep(0.01)
        finally:
            state["in_flight"] -= 1

        rectifying = bool(previous) and state["calls"][perspective] > 1
        if perspective == "definition":
            return (
                CommitPerspectiveDraft(
                    content=DEFINITION_CONTENT,
                    document_type="definition",
                    category="definitions",
                    area="sistemas" if rectifying else "todavia-inexistente",
                    title="Local vector index definition",
                    model="test/model",
                ),
                None,
            )
        return (
            CommitPerspectiveDraft(
                content=CONTENT,
                document_type="decision",
                category="decisions",
                area="todavia-inexistente",
                title="Local vector index decision",
                model="test/model",
            ),
            None,
        )

    monkeypatch.setattr(
        CommitNormalizerService, "perspective_provider", perspective_provider
    )
    monkeypatch.setattr(
        CommitNormalizerService, "draft_perspective", draft_perspective
    )
    return state


def _prepare_multi_document(
    client, headers, operation_id: str, *, content: str = "original contribution"
):
    return client.post(
        "/api/v1/knowledge/commit",
        json={
            "content": content,
            "operation_id": operation_id,
            "action": "prepare",
            "perspectives": ["definition", "decision"],
        },
        headers=headers,
    )


def test_multi_document_prepare_and_approve_commit_one_sha(
    knowledge_api_client, monkeypatch
):
    _seed_definitions_area(knowledge_api_client.git)
    _stub_perspective_drafts(monkeypatch)
    client = knowledge_api_client.client
    head = knowledge_api_client.git.head_commit()

    prepared = _prepare_multi_document(
        client, knowledge_api_client.headers, "multi-api-1"
    )
    assert prepared.status_code == 200, prepared.text
    body = prepared.json()
    assert body["status"] == "ready"
    assert body["clarification"] is None
    assert len(body["documents"]) == 2
    assert {document["type"] for document in body["documents"]} == {
        "definition",
        "decision",
    }
    assert all(document["links"] for document in body["documents"])
    assert knowledge_api_client.git.head_commit() == head

    committed = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "multi-api-1", "action": "approve"},
        headers=knowledge_api_client.headers,
    )
    assert committed.status_code == 200, committed.text
    committed_body = committed.json()
    assert committed_body["status"] == "committed"
    assert committed_body["commit"]
    assert len(committed_body["documents"]) == 2
    assert all(
        document["commit"] == committed_body["commit"]
        for document in committed_body["documents"]
    )
    assert committed_body["decision"]["action"] == "approve"
    assert committed_body["decision"]["commit"] == committed_body["commit"]
    assert committed_body["document_index_status"] == "ready"
    assert committed_body["commit_artifact_status"] == "ready"
    assert committed_body["decision"]["document_index_status"] == "ready"
    assert committed_body["decision"]["commit_artifact_status"] == "ready"
    assert knowledge_api_client.git.head_commit() == committed_body["commit"]

    repeated = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "multi-api-1", "action": "approve"},
        headers=knowledge_api_client.headers,
    )
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["commit"] == committed_body["commit"]
    assert knowledge_api_client.git.head_commit() == committed_body["commit"]


def test_multi_document_rectification_then_human_clarification_commits_one_sha(
    knowledge_api_client, monkeypatch
):
    """Especialistas encadenados, una rectificación, aclaración humana y un SHA."""
    _seed_definitions_area(knowledge_api_client.git)
    state = _stub_rectifying_perspectives(monkeypatch)
    client = knowledge_api_client.client
    git = knowledge_api_client.git
    head = git.head_commit()

    prepared = _prepare_multi_document(
        client, knowledge_api_client.headers, "multi-api-6"
    )

    assert prepared.status_code == 200, prepared.text
    body = prepared.json()
    assert body["status"] == "needs_clarification"
    assert body["needs"] == "document"
    assert len(body["documents"]) == 2
    # Pasos encadenados: ninguna llamada se solapa y la definición se
    # rectifica antes de que empiece la decisión.
    assert state["max_in_flight"] == 1
    assert state["order"] == [
        "definition",
        "definition",
        "decision",
        "decision",
    ]
    assert state["calls"] == {"definition": 2, "decision": 2}

    definition = next(
        document
        for document in body["documents"]
        if document["type"] == "definition"
    )
    decision = next(
        document for document in body["documents"] if document["type"] == "decision"
    )
    assert definition["rectification_status"] == "applied"
    assert definition["rectification_attempts"] == 1
    assert definition["status"] == "ready"
    assert decision["rectification_status"] == "failed"
    assert decision["rectification_attempts"] == 1
    assert decision["status"] == "needs_clarification"
    assert body["clarification"]["document_ids"] == [decision["document_id"]]
    assert git.head_commit() == head
    assert not git.exists(definition["path"])
    assert not git.exists(decision["path"])

    continued = client.post(
        "/api/v1/knowledge/commit",
        json={
            "operation_id": "multi-api-6",
            "action": "prepare",
            "clarifications": [
                {"document_id": decision["document_id"], "area": "sistemas"}
            ],
        },
        headers=knowledge_api_client.headers,
    )

    assert continued.status_code == 200, continued.text
    continued_body = continued.json()
    assert continued_body["operation_id"] == "multi-api-6"
    assert continued_body["status"] == "ready"
    assert continued_body["clarification"] is None
    # La aclaración humana no vuelve a convocar especialistas.
    assert state["calls"] == {"definition": 2, "decision": 2}
    assert git.head_commit() == head

    approved = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "multi-api-6", "action": "approve"},
        headers=knowledge_api_client.headers,
    )

    assert approved.status_code == 200, approved.text
    approved_body = approved.json()
    assert approved_body["status"] == "committed"
    commit = approved_body["commit"]
    assert commit
    assert git.head_commit() == commit
    paths = {document["path"] for document in approved_body["documents"]}
    assert len(paths) == 2
    assert set(git.commit_bundle(commit).paths) == paths
    assert all(
        document["commit"] == commit
        for document in approved_body["documents"]
    )
    committed = {
        document["type"]: document["path"]
        for document in approved_body["documents"]
    }
    assert git.head_commit_for(committed["definition"]) == commit
    assert git.head_commit_for(committed["decision"]) == commit
    assert approved_body["document_index_status"] == "ready"
    assert approved_body["commit_artifact_status"] == "ready"
    with sqlite3.connect(knowledge_api_client.db_path) as connection:
        kinds = {
            row[0]
            for row in connection.execute(
                "select kind from commit_index_records where commit_sha = ?",
                (commit,),
            )
        }
    assert kinds == {"memo", "diff"}


def test_multi_document_prepare_rejects_blank_perspectives(
    knowledge_api_client, monkeypatch
):
    _seed_definitions_area(knowledge_api_client.git)
    _stub_perspective_drafts(monkeypatch)
    client = knowledge_api_client.client
    head = knowledge_api_client.git.head_commit()

    response = client.post(
        "/api/v1/knowledge/commit",
        json={
            "content": "contribution",
            "operation_id": "multi-api-blank",
            "action": "prepare",
            "perspectives": ["", "   "],
        },
        headers=knowledge_api_client.headers,
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    assert knowledge_api_client.git.head_commit() == head


def test_multi_document_prepare_rejects_duplicate_perspectives(
    knowledge_api_client, monkeypatch
):
    _seed_definitions_area(knowledge_api_client.git)
    _stub_perspective_drafts(monkeypatch)
    client = knowledge_api_client.client
    head = knowledge_api_client.git.head_commit()

    response = client.post(
        "/api/v1/knowledge/commit",
        json={
            "content": "contribution",
            "operation_id": "multi-api-duplicate",
            "action": "prepare",
            "perspectives": ["Arquitectura", "arquitectura"],
        },
        headers=knowledge_api_client.headers,
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "VALIDATION_FAILED"
    assert knowledge_api_client.git.head_commit() == head


def test_multi_document_clarification_continues_the_same_operation(
    knowledge_api_client, monkeypatch
):
    _seed_definitions_area(knowledge_api_client.git)
    _stub_perspective_drafts(monkeypatch, invalid_decision_area=True)
    client = knowledge_api_client.client
    head = knowledge_api_client.git.head_commit()

    prepared = _prepare_multi_document(
        client, knowledge_api_client.headers, "multi-api-2"
    )
    assert prepared.status_code == 200, prepared.text
    body = prepared.json()
    assert body["status"] == "needs_clarification"
    assert body["clarification"] is not None
    invalid = next(
        document
        for document in body["documents"]
        if document["type"] == "decision"
    )
    assert body["clarification"]["document_ids"] == [invalid["document_id"]]

    continued = client.post(
        "/api/v1/knowledge/commit",
        json={
            "operation_id": "multi-api-2",
            "action": "prepare",
            "clarifications": [
                {
                    "document_id": invalid["document_id"],
                    "type": "decision",
                    "area": "sistemas",
                }
            ],
        },
        headers=knowledge_api_client.headers,
    )
    assert continued.status_code == 200, continued.text
    continued_body = continued.json()
    assert continued_body["operation_id"] == "multi-api-2"
    assert continued_body["status"] == "ready"
    assert continued_body["clarification"] is None
    decision = next(
        document
        for document in continued_body["documents"]
        if document["type"] == "decision"
    )
    assert decision["area"] == "sistemas"
    assert knowledge_api_client.git.head_commit() == head


def test_multi_document_decline_clears_and_writes_no_git(
    knowledge_api_client, monkeypatch
):
    _seed_definitions_area(knowledge_api_client.git)
    _stub_perspective_drafts(monkeypatch)
    client = knowledge_api_client.client
    prepared = _prepare_multi_document(
        client, knowledge_api_client.headers, "multi-api-3"
    )
    assert prepared.status_code == 200, prepared.text
    head = knowledge_api_client.git.head_commit()

    declined = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "multi-api-3", "action": "decline"},
        headers=knowledge_api_client.headers,
    )

    assert declined.status_code == 200, declined.text
    body = declined.json()
    assert body["status"] == "rejected"
    assert body["documents"] == []
    assert body["content"] == ""
    assert body["decision"]["action"] == "decline"
    assert knowledge_api_client.git.head_commit() == head


def test_multi_document_approval_git_failure_returns_500(
    knowledge_api_client, monkeypatch
):
    """Un fallo de Git no confirma parcialmente ni publica índices."""
    _seed_definitions_area(knowledge_api_client.git)
    _stub_perspective_drafts(monkeypatch)
    client = knowledge_api_client.client
    git = knowledge_api_client.git
    prepared = _prepare_multi_document(
        client, knowledge_api_client.headers, "multi-api-5"
    )
    assert prepared.status_code == 200, prepared.text
    document_paths = [
        document["path"] for document in prepared.json()["documents"]
    ]
    assert len(document_paths) == 2
    head = git.head_commit()

    from src.modules.documents.git.services import GitService

    original_commit = GitService.commit

    def failing_commit(self, *args, **kwargs):
        raise RuntimeError("git down")

    monkeypatch.setattr(GitService, "commit", failing_commit)

    response = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "multi-api-5", "action": "approve"},
        headers=knowledge_api_client.headers,
    )

    assert response.status_code == 500, response.text
    assert response.json()["error"]["code"] == "COMMIT_FAILED"
    # Ningún documento quedó escrito, preparado en el índice ni indexado.
    assert git.head_commit() == head
    assert all(not git.exists(path) for path in document_paths)
    with sqlite3.connect(knowledge_api_client.db_path) as connection:
        assert (
            connection.execute(
                "select count(*) from commit_index_records"
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "select count(*) from knowledge_embeddings"
            ).fetchone()[0]
            == 0
        )
        operation = connection.execute(
            "select status, failure_code from knowledge_commit_operations "
            "where operation_id = 'multi-api-5'"
        ).fetchone()
    assert operation == ("ready", "COMMIT_FAILED")

    # El fallo es auditable y la operación sigue siendo aprobable.
    monkeypatch.setattr(GitService, "commit", original_commit)
    retried = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "multi-api-5", "action": "approve"},
        headers=knowledge_api_client.headers,
    )

    assert retried.status_code == 200, retried.text
    retried_body = retried.json()
    assert retried_body["status"] == "committed"
    assert git.head_commit() == retried_body["commit"]
    assert set(git.commit_bundle(retried_body["commit"]).paths) == set(
        document_paths
    )


def test_multi_document_reject_routes_to_decline_semantics(
    knowledge_api_client, monkeypatch
):
    _seed_definitions_area(knowledge_api_client.git)
    _stub_perspective_drafts(monkeypatch)
    client = knowledge_api_client.client
    prepared = _prepare_multi_document(
        client, knowledge_api_client.headers, "multi-api-4"
    )
    assert prepared.status_code == 200, prepared.text
    head = knowledge_api_client.git.head_commit()

    rejected = client.post(
        "/api/v1/knowledge/commit",
        json={"operation_id": "multi-api-4", "action": "reject"},
        headers=knowledge_api_client.headers,
    )

    assert rejected.status_code == 200, rejected.text
    body = rejected.json()
    assert body["status"] == "rejected"
    assert body["documents"] == []
    assert body["decision"]["action"] == "decline"
    assert knowledge_api_client.git.head_commit() == head


def test_search_does_not_run_when_the_refiner_cannot_produce_a_valid_command(
    knowledge_api_client, monkeypatch
):
    from src.modules.knowledge.command import refiner as refiner_module

    class BrokenRefiner:
        async def refine(self, content, problem, *, locale="", operation_id=""):
            return "$[search] todavía desordenado"

    async def factory(db=None, cache=None):
        return BrokenRefiner()

    monkeypatch.setattr(
        refiner_module, "configured_command_refiner", factory
    )

    search = knowledge_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"content": "$[search] prueba\nplot!"},
        headers=knowledge_api_client.headers,
    )

    assert search.status_code == 200, search.text
    body = search.json()
    assert body["hits"] == []
    assert body["clarification"]

