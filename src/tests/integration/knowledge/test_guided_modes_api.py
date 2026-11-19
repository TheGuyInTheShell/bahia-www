"""API: presupuestos por modo, citas y cobertura parcial.

Usa un repositorio Git temporal y una base SQLite en memoria, como el
resto de pruebas de integración de Knowledge.
"""

import json
import sqlite3
import uuid
from typing import cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Table
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from main import app


@pytest.fixture
def guided_api_client(tmp_path, monkeypatch):
    from core.config.settings import settings
    from core.database import get_async_db
    from core.security.shield.provider import ResolverProvider
    from core.security.shield.shield import Shield
    from src.modules.documents.git.schemas import CommitContext
    from src.modules.documents.git.services import GitService
    from src.modules.options.models import Options

    repos = tmp_path / "repos"
    monkeypatch.setattr(settings, "WORKSPACE_REPOS_ROOT", repos)
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    monkeypatch.setattr(settings, "KNOWLEDGE_REPO_REF", "knowledge")

    from core.lib.register.container import reset

    reset()

    git = GitService(repos / "knowledge", repo_id="knowledge")
    git.ensure_repository()
    git.write_atomic(
        "decisions/sistemas/index.md",
        "---\ntype: decision\ntitle: Sistemas\n"
        'description: "Documents vectoriales del corpus decisiones"\n'
        "---\n\n# Sistemas\n\nÁrea para documentos vectoriales.\n",
    )
    git.commit(
        ["decisions/sistemas/index.md"],
        "Seed area",
        CommitContext(user_id=1, user_label="Test", operation_id="seed"),
    )
    for name in ("uno", "dos"):
        path = f"decisions/sistemas/{name}.md"
        git.write_atomic(path, f"# {name}\n\nDecisiones vectoriales comunes del corpus.\n")
        git.commit(
            [path],
            f"Seed {name}",
            CommitContext(user_id=1, user_label="Test", operation_id="seed"),
        )

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'app.db'}")

    async def prepare_database():
        async with engine.begin() as connection:
            await connection.run_sync(cast(Table, Options.__table__).create)

    import asyncio

    asyncio.run(prepare_database())
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async def override_db():
        async with session_factory() as session:
            yield session

    from src.modules.users.services import UsersService

    async def fake_current_user(self, token, db=None):
        return type("User", (), {"id": 1})(), None

    monkeypatch.setattr(UsersService, "get_current_user_api", fake_current_user)
    app.dependency_overrides[get_async_db] = override_db

    class AllowAll(ResolverProvider):
        def resolve(self, *args, **kwargs):
            return True

    original = Shield._resolvers.get("Knowledge API")
    Shield._resolvers["Knowledge API"] = AllowAll()

    from src.modules.ai.providers.contracts import SynthesisResult

    synthesis_calls = []

    class FakeSynthesisProvider:
        async def generate(self, input):
            synthesis_calls.append(input)
            return SynthesisResult(
                text="<result>Síntesis con cita</result>",
                citations=tuple(source.reference for source in input.context),
                model="test",
                language=input.language,
            )

    import src.modules.knowledge.find.services as find_module

    async def factory(db=None, cache=None):
        return FakeSynthesisProvider()

    monkeypatch.setattr(find_module, "configured_synthesis_provider", factory)

    from src.modules.ai.providers.contracts import (
        ResearchPlanningAction,
        ResearchPlanningResult,
        ResearchSpecialistResult,
        ResearchToolReviewResult,
        ResearchVerificationResult,
    )
    import src.modules.knowledge.search.planner as planner_module

    class FakeResearchPlanner:
        """Plan determinista para probar los modos, no la planificación."""

        async def plan_research(self, input):
            if input.memory:
                return ResearchPlanningResult()
            terms = {
                word.casefold()
                for word in input.instruction.replace("¿", " ").replace("?", " ").split()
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
            )
            if not selected:
                return ResearchPlanningResult(
                    clarification="Which knowledge area would you like to research?"
                )
            return ResearchPlanningResult(
                actions=tuple(
                    ResearchPlanningAction(
                        destination.id, input.instruction
                    )
                    for destination in selected[: max(1, input.remaining_budget)]
                )
            )

        async def run_research_specialist(self, input):
            return ResearchSpecialistResult(
                findings="Evidence reviewed.",
                references=tuple(item.reference for item in input.evidence),
            )

        async def review_research_tool(self, input):
            return ResearchToolReviewResult(approved=True)

        async def verify_research(self, input):
            if (
                input.remaining_retrieval_budget <= 0
                and input.remaining_rounds > 0
            ):
                return ResearchVerificationResult(status="no_progress")
            if input.remaining_rounds <= 0 or input.remaining_retrieval_budget <= 0:
                return ResearchVerificationResult(status="continue")
            return ResearchVerificationResult(status="complete")

    async def planner_factory(db=None, cache=None):
        return FakeResearchPlanner()

    monkeypatch.setattr(
        planner_module,
        "configured_research_planner_provider",
        planner_factory,
    )

    with TestClient(app, client=("127.0.0.1", 50031)) as client:
        yield type(
            "GuidedApi",
            (),
            {
                "client": client,
                "git": git,
                "db_path": tmp_path / "app.db",
                "synthesis_calls": synthesis_calls,
                "headers": {"Authorization": "Bearer test"},
            },
        )()

    app.dependency_overrides.pop(get_async_db, None)
    if original:
        Shield._resolvers["Knowledge API"] = original
    else:
        Shield._resolvers.pop("Knowledge API", None)


def _seed_openrouter_budgets(db_path, **overrides):
    """Persiste presupuestos reales en la configuración cacheada de AI Options."""
    from src.modules.ai.configuration import DEFAULT_OPENROUTER_SETTINGS

    payload = {**DEFAULT_OPENROUTER_SETTINGS, **overrides}
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "insert into options "
            "(context, name, value, uid, created_at, updated_at, is_deleted) "
            "values (?, ?, ?, ?, datetime('now'), datetime('now'), 0)",
            (
                "ai",
                "openrouter",
                json.dumps(payload, separators=(",", ":")),
                uuid.uuid4().hex,
            ),
        )
        connection.commit()


def _seed_definitions_area(git):
    from src.modules.documents.areas import area_index_content
    from src.modules.documents.git.schemas import CommitContext

    index_path = "definitions/sistemas/index.md"
    document_path = "definitions/sistemas/vector.md"
    git.write_atomic(
        index_path,
        area_index_content(
            "definitions",
            "Sistemas",
            "Definiciones vectoriales del corpus.",
        ),
    )
    git.write_atomic(
        document_path,
        "---\ntype: definition\ntitle: Vector\n"
        "description: Definición de los documentos vectoriales.\n---\n\n"
        "Los documentos vectoriales se indexan desde Git.\n",
    )
    git.commit(
        [index_path, document_path],
        "Seed definitions",
        CommitContext(user_id=1, user_label="Test", operation_id="seed"),
    )


def test_search_exposes_the_partial_coverage_signal(guided_api_client):
    response = guided_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"query": "vectoriales"},
        headers=guided_api_client.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["partial_coverage"] is False
    assert body["hits"]
    assert body["ambiguous"] is False


def test_search_one_reports_ambiguity_instead_of_asserting_a_winner(
    guided_api_client,
):
    response = guided_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"query": "vectoriales", "mode": "search:one"},
        headers=guided_api_client.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ambiguous"] is True
    assert len(body["hits"]) >= 2


def test_find_answers_with_exact_citations_and_partial_coverage(guided_api_client):
    response = guided_api_client.client.post(
        "/api/v1/knowledge/find",
        json={"content": "$[find]\n<query>vectoriales</query>"},
        headers=guided_api_client.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"] == "<result>Síntesis con cita</result>"
    assert body["citations"]
    assert body["partial_coverage"] is False


def test_quota_exhaustion_synthesizes_separately_with_citations(guided_api_client):
    """La cuota se agota, la síntesis corre aparte y la respuesta cita lo recuperado."""
    _seed_definitions_area(guided_api_client.git)
    _seed_openrouter_budgets(
        guided_api_client.db_path,
        search_budget=1,
        find_budget=1,
        synthesis_budget=1,
    )
    headers = guided_api_client.headers

    search = guided_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"query": "vectoriales"},
        headers=headers,
    )

    assert search.status_code == 200, search.text
    body = search.json()
    assert body["clarification"] is None
    assert body["partial_coverage"] is True
    assert body["hits"]
    # Dos destinos compiten por la consulta; la cuota solo alcanzó a uno.
    assert {hit["path"].split("/")[0] for hit in body["hits"]} == {"decisions"}

    find = guided_api_client.client.post(
        "/api/v1/knowledge/find",
        json={"content": "$[find]\n<query>vectoriales</query>"},
        headers=headers,
    )

    assert find.status_code == 200, find.text
    found = find.json()
    assert found["partial_coverage"] is True
    assert found["summary"] == "<result>Síntesis con cita</result>"
    assert found["citations"]
    # Una sola invocación de síntesis, separada de la cuota de investigación.
    assert len(guided_api_client.synthesis_calls) == 1
    sources = guided_api_client.synthesis_calls[0].context
    assert [source.reference for source in sources] == found["citations"]
    assert {source.path.split("/")[0] for source in sources} == {"decisions"}


def test_trace_header_is_rejected_before_the_service_when_disabled(
    guided_api_client, monkeypatch
):
    from core.config.settings import settings
    from src.modules.knowledge.search.services import KnowledgeSearchService

    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", False)
    spy = pytest.importorskip("unittest.mock").AsyncMock()
    monkeypatch.setattr(KnowledgeSearchService, "guided_search", spy)

    response = guided_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"query": "vectoriales"},
        headers={
            **guided_api_client.headers,
            "X-Bahia-Trace-Run": str(uuid.uuid4()),
        },
    )

    assert response.status_code == 403, response.text
    spy.assert_not_awaited()


def test_trace_header_rejects_a_malformed_run_id_before_the_service(
    guided_api_client, monkeypatch
):
    from core.config.settings import settings
    from src.modules.knowledge.search.services import KnowledgeSearchService

    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)
    spy = pytest.importorskip("unittest.mock").AsyncMock()
    monkeypatch.setattr(KnowledgeSearchService, "guided_search", spy)

    response = guided_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"query": "vectoriales"},
        headers={**guided_api_client.headers, "X-Bahia-Trace-Run": "not-a-uuid"},
    )

    assert response.status_code == 422, response.text
    spy.assert_not_awaited()


def test_trace_header_binds_the_authenticated_user_and_run(
    guided_api_client, monkeypatch
):
    from types import SimpleNamespace

    from core.config.settings import settings
    from core.lib.debug import session_trace
    from src.modules.knowledge.search.services import KnowledgeSearchService

    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)
    captured = {}
    run = str(uuid.uuid4())

    async def fake_search(self, mode, query, area=None, limit=None, db=None, locale=None):
        captured["trace"] = session_trace.current_test_trace()
        return (
            SimpleNamespace(
                hits=[], retrieval="lexical", clarification=None, partial_coverage=False
            ),
            None,
        )

    monkeypatch.setattr(KnowledgeSearchService, "guided_search", fake_search)

    response = guided_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"query": "vectoriales"},
        headers={**guided_api_client.headers, "X-Bahia-Trace-Run": run},
    )

    assert response.status_code == 200, response.text
    assert captured["trace"] is not None
    assert captured["trace"].user_id == 1
    assert captured["trace"].run_id == run
    assert session_trace.current_test_trace() is None


def test_a_request_without_the_header_keeps_normal_behavior(
    guided_api_client, monkeypatch
):
    from types import SimpleNamespace

    from core.config.settings import settings
    from core.lib.debug import session_trace
    from src.modules.knowledge.search.services import KnowledgeSearchService

    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)
    captured = {}

    async def fake_search(self, mode, query, area=None, limit=None, db=None, locale=None):
        captured["trace"] = session_trace.current_test_trace()
        return (
            SimpleNamespace(
                hits=[], retrieval="lexical", clarification=None, partial_coverage=False
            ),
            None,
        )

    monkeypatch.setattr(KnowledgeSearchService, "guided_search", fake_search)

    response = guided_api_client.client.post(
        "/api/v1/knowledge/search",
        json={"query": "vectoriales"},
        headers=guided_api_client.headers,
    )

    assert response.status_code == 200, response.text
    assert captured["trace"] is None


def test_find_reports_partial_when_retrieval_ends_with_rounds_left(
    guided_api_client,
):
    _seed_definitions_area(guided_api_client.git)
    _seed_openrouter_budgets(
        guided_api_client.db_path,
        find_budget=3,
        search_budget=1,
        synthesis_budget=1,
    )

    response = guided_api_client.client.post(
        "/api/v1/knowledge/find",
        json={"content": "$[find]\n<query>vectoriales</query>"},
        headers=guided_api_client.headers,
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["partial_coverage"] is True
    assert body["summary"]
    assert body["citations"]


def test_search_one_traces_the_selected_reference_and_ambiguity(
    guided_api_client, monkeypatch
):
    from types import SimpleNamespace

    from core.config.settings import settings
    from core.lib.debug import session_trace
    from src.modules.documents.search.schemas import SearchHit
    from src.modules.knowledge.search.services import KnowledgeSearchService

    monkeypatch.setattr(settings, "KNOWLEDGE_TEST_TRACE_ENABLED", True)
    captured: list[dict] = []
    monkeypatch.setattr(
        session_trace,
        "_publish",
        lambda payload: captured.append(payload["data"]),
    )

    def hit(reference: str, score: float) -> SearchHit:
        return SearchHit(
            reference=reference,
            path=reference.split("@", 1)[0],
            commit="c" * 40,
            excerpt=f"Extracto de {reference}",
            score=score,
            source_kind="document",
        )

    runs = [str(uuid.uuid4()), str(uuid.uuid4())]
    hits_by_run = {
        runs[0]: [hit("decisions/sistemas/uno.md@a", 0.95), hit("decisions/sistemas/dos.md@b", 0.90)],
        runs[1]: [hit("decisions/sistemas/uno.md@a", 0.95)],
    }

    async def fake_search(self, mode, query, area=None, limit=None, db=None, locale=None):
        trace = session_trace.current_test_trace()
        assert trace is not None
        run_id = trace.run_id
        return (
            SimpleNamespace(
                hits=hits_by_run[run_id],
                retrieval="semantic",
                clarification=None,
                partial_coverage=False,
            ),
            None,
        )

    monkeypatch.setattr(KnowledgeSearchService, "guided_search", fake_search)

    for run_id in runs:
        response = guided_api_client.client.post(
            "/api/v1/knowledge/search",
            json={"content": "$[search:one]\n<query>vectoriales</query>"},
            headers={**guided_api_client.headers, "X-Bahia-Trace-Run": run_id},
        )
        assert response.status_code == 200, response.text

    events = [
        event for event in captured if event["event"] == "search.one.selection"
    ]
    assert len(events) == 2
    ambiguous, selected = events
    assert ambiguous["run_id"] == runs[0]
    assert ambiguous["data"]["ambiguous"] is True
    assert ambiguous["data"]["hit_count"] == 2
    assert ambiguous["data"]["selected_reference"] is None
    assert ambiguous["data"]["references"] == [
        "decisions/sistemas/uno.md@a",
        "decisions/sistemas/dos.md@b",
    ]
    assert selected["run_id"] == runs[1]
    assert selected["data"]["ambiguous"] is False
    assert selected["data"]["hit_count"] == 1
    assert selected["data"]["selected_reference"] == "decisions/sistemas/uno.md@a"
