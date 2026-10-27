"""Taxonomía acordada del corpus.

Knowledge y cada workspace comparten seis categorías. Cada categoría se
subdivide por área semántica y cada carpeta tiene su propio ``index.md``.
"""

from pathlib import Path

from src.modules.documents.constants import (
    CATEGORY_TYPES,
    KNOWLEDGE_CATEGORIES,
    KNOWLEDGE_SHARED_AREA,
    WORKSPACE_CATEGORIES,
)
from src.modules.documents.git.services import GitService
from src.modules.documents.proposal.validation import ValidationService
from src.modules.documents.search.services import DocumentService

EXPECTED_CATEGORIES = (
    "definitions",
    "workflows",
    "jobs",
    "reports",
    "decisions",
    "artifacts",
)


def test_knowledge_and_workspace_share_the_same_six_categories():
    assert KNOWLEDGE_CATEGORIES == EXPECTED_CATEGORIES
    assert WORKSPACE_CATEGORIES == EXPECTED_CATEGORIES


def test_every_category_has_an_okf_type():
    assert CATEGORY_TYPES == {
        "definitions": "definition",
        "workflows": "workflow",
        "jobs": "job",
        "reports": "report",
        "decisions": "decision",
        "artifacts": "artifact",
    }


def test_definitions_and_workflows_are_valid_okf_document_types():
    validator = ValidationService(GitService(Path("."), repo_id="taxonomy"))
    for document_type in ("definition", "workflow"):
        content = (
            "---\n"
            f"type: {document_type}\n"
            "title: Documento\n"
            "description: Descripción\n"
            "---\n\nContenido.\n"
        )
        assert validator.validate_okf(content) == []


def test_a_flat_category_document_exposes_its_category_and_area():
    documents = DocumentService(GitService(Path("."), repo_id="taxonomy"))

    summary = documents._area_of("definitions/sistemas/rag.md"), documents._category_of(
        "definitions/sistemas/rag.md"
    )

    assert summary == ("sistemas", "definitions")


def test_a_job_document_exposes_its_area_not_the_job_title():
    documents = DocumentService(GitService(Path("."), repo_id="taxonomy"))

    summary = documents._area_of("jobs/sistemas/incidente-42/index.md"), documents._category_of(
        "jobs/sistemas/incidente-42/index.md"
    )

    assert summary == ("sistemas", "jobs")


def test_shared_is_the_initial_area_in_every_category():
    assert KNOWLEDGE_SHARED_AREA == "shared"
