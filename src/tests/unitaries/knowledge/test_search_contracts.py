import pytest
from pydantic import ValidationError
from fastapi import HTTPException

from src.api.knowledge.controller import (
    _ensure_find_command,
    _ensure_search_command,
)
from src.api.knowledge.types import (
    KnowledgeFindResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
)


def test_search_request_rejects_find_mode():
    with pytest.raises(ValidationError):
        KnowledgeSearchRequest.model_validate({"content": "$[find] question", "mode": "find"})


def test_find_response_contains_synthesis_without_search_hits():
    response = KnowledgeFindResponse(
        summary="Summary",
        citations=["definitions/topic/index.md@abc"],
    )

    assert response.model_dump() == {
        "scope": "global",
        "retrieval": "semantic",
        "clarification": None,
        "summary": "Summary",
        "citations": ["definitions/topic/index.md@abc"],
        "partial_coverage": False,
    }


def test_search_response_contains_hits_without_synthesis_fields():
    response = KnowledgeSearchResponse(hits=[])

    assert response.model_dump() == {
        "scope": "global",
        "retrieval": "lexical",
        "ambiguous": False,
        "clarification": None,
        "hits": [],
        "partial_coverage": False,
    }


def test_search_response_exposes_the_partial_coverage_signal():
    response = KnowledgeSearchResponse(hits=[], partial_coverage=True)

    assert response.model_dump()["partial_coverage"] is True


def test_find_response_exposes_the_partial_coverage_signal():
    response = KnowledgeFindResponse(summary="Summary", citations=[], partial_coverage=True)

    assert response.model_dump()["partial_coverage"] is True


def test_search_and_find_are_distinct_api_routes():
    from main import app

    paths = app.openapi()["paths"]

    assert "/api/v1/knowledge/search" in paths
    assert "/api/v1/knowledge/find" in paths


def test_search_endpoint_rejects_find_marker_before_normalization():
    with pytest.raises(HTTPException) as error:
        _ensure_search_command("$[find]\nplain text that needs normalization")

    assert error.value.status_code == 422


def test_find_endpoint_rejects_other_markers_before_normalization():
    with pytest.raises(HTTPException) as error:
        _ensure_find_command("$[search]\nplain text that needs normalization")

    assert error.value.status_code == 422


def test_find_endpoint_allows_unformatted_find_content_to_be_normalized():
    _ensure_find_command("$[find]\nplain text that needs normalization")
