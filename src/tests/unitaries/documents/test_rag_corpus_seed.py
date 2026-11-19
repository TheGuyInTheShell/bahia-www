"""Corpus de prueba del RAG.

La arquitectura pactada separa categorías en Knowledge y en cada workspace.
El sembrador de desarrollo debe reproducirla en un entorno limpio sin
duplicar documentos ni crear commits vacíos.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from src.modules.documents.constants import (
    KNOWLEDGE_CATEGORIES,
    KNOWLEDGE_SHARED_AREA,
    WORKSPACE_CATEGORIES,
)
from src.modules.documents.git.schemas import CommitContext
from src.modules.documents.git.services import GitService
from src.modules.documents.proposal.validation import ValidationService
from src.modules.documents.search.services import read_frontmatter

BACKEND_ROOT = Path(__file__).resolve().parents[4]
FIXTURES = BACKEND_ROOT / "data" / "fixtures" / "rag"
SEED_SCRIPT = BACKEND_ROOT / "scripts" / "dev" / "seed_rag_corpus.py"

SINGULAR = {
    "definitions": "definition",
    "workflows": "workflow",
    "jobs": "job",
    "reports": "report",
    "decisions": "decision",
    "artifacts": "artifact",
}

AREAS = ("shared", "sistemas")


def _seed_module():
    spec = importlib.util.spec_from_file_location("seed_rag_corpus", SEED_SCRIPT)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _assert_area(git: GitService, area: str, category: str) -> None:
    index = f"{area}/index.md"
    assert git.exists(index), f"missing {index}"
    assert read_frontmatter(git.read(index)).get("type") == SINGULAR[category]

    for path in git.list_documents(area):
        content = git.read(path)
        validator = ValidationService(git)
        assert validator.validate_okf(content) == []
        assert validator.validate_area(path, content, area) == []


def test_the_tracked_fixtures_cover_every_category():
    knowledge = GitService(
        FIXTURES / "knowledge", repo_id="fixture-knowledge"
    )
    workspace = GitService(
        FIXTURES / "workspace", repo_id="fixture-workspace"
    )

    for category in KNOWLEDGE_CATEGORIES:
        for area in AREAS:
            _assert_area(knowledge, f"{category}/{area}", category)

    for category in WORKSPACE_CATEGORIES:
        for area in AREAS:
            _assert_area(workspace, f"{category}/{area}", category)


def test_the_seed_reproduces_the_corpus_in_a_clean_root(tmp_path: Path):
    seed = _seed_module()

    seed.seed_corpus(tmp_path / "repos", FIXTURES)

    knowledge = GitService(tmp_path / "repos" / "knowledge", repo_id="knowledge")
    workspace = GitService(
        tmp_path / "repos" / "quickstart-workspace", repo_id="quickstart-workspace"
    )
    assert knowledge.head_commit()
    assert workspace.head_commit()
    for category in KNOWLEDGE_CATEGORIES:
        for area in AREAS:
            _assert_area(knowledge, f"{category}/{area}", category)
    for category in WORKSPACE_CATEGORIES:
        for area in AREAS:
            _assert_area(workspace, f"{category}/{area}", category)


def test_running_the_seed_twice_creates_no_extra_commits(tmp_path: Path):
    seed = _seed_module()
    root = tmp_path / "repos"

    seed.seed_corpus(root, FIXTURES)
    first = GitService(root / "knowledge", repo_id="knowledge").head_commit()
    second = seed.seed_corpus(root, FIXTURES)
    after = GitService(root / "knowledge", repo_id="knowledge").head_commit()

    assert second == {"knowledge": [], "quickstart-workspace": []}
    assert after == first


def test_pruning_known_legacy_paths_is_explicit(tmp_path: Path):
    seed = _seed_module()
    root = tmp_path / "repos"
    seed.seed_corpus(root, FIXTURES)
    workspace = GitService(root / "quickstart-workspace", repo_id="quickstart-workspace")
    legacy = "jobs/monthly-close.md"
    workspace.write_atomic(legacy, "# Estructura anterior\n")
    workspace.commit(
        [legacy],
        "Legacy",
        CommitContext(user_id=1, user_label="Test", operation_id="legacy"),
    )

    seed.seed_corpus(root, FIXTURES)
    assert workspace.exists(legacy)

    seed.seed_corpus(root, FIXTURES, prune_legacy=True)
    assert not workspace.exists(legacy)


@pytest.mark.parametrize(
    "legacy",
    ["knowledge/reports/shared/reports/daily.md"],
)
def test_the_seed_fixtures_do_not_keep_legacy_nested_paths(legacy: str):
    assert not (FIXTURES / legacy).exists()
