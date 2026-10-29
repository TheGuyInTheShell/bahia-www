"""Flujo E2E: commit, índice memo/diff y búsqueda con citas.

Usa un repositorio temporal, una base SQLite en memoria y un provider
determinista. No depende del corpus ni de la base local.
"""

import pytest
from fastapi.testclient import TestClient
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
    import src.modules.knowledge.search.services as search_module
    from core.lib.register.container import reset

    reset()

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
                await connection.run_sync(table.create)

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

