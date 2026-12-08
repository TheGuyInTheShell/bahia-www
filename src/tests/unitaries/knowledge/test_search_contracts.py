import pytest
from pydantic import ValidationError
from fastapi import HTTPException

from src.api.knowledge.controller import (
    _ensure_find_command,
    _ensure_search_command,
)
from src.api.knowledge.types import (
    KnowledgeFindRequest,
    KnowledgeFindResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    KnowledgeGetRequest,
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
        "output_format": "synthesis",
        "content": None,
        "documents": [],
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
        "output_format": "references",
        "content": None,
        "citations": [],
        "documents": [],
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
    assert "/api/v1/knowledge/get" in paths


@pytest.mark.parametrize(
    "output_format",
    ["references", "raw", "summary", "synthesis", "mixed"],
)
def test_search_and_find_requests_accept_response_formats(output_format):
    search = KnowledgeSearchRequest(query="question", output_format=output_format)
    find = KnowledgeFindRequest(
        content="$[find]\n<query>question</query>",
        output_format=output_format,
    )

    assert search.output_format == output_format
    assert find.output_format == output_format


def test_get_request_accepts_mixed_document_and_block_references():
    request = KnowledgeGetRequest(
        items=KnowledgeGetRequest.model_validate({
            "items": [
            {"reference": "definitions/systems/rag.md@0123456789ab"},
            {
                "reference": "workflows/systems/deploy.md@abcdef012345",
                "start_line": 4,
                "end_line": 12,
            },
            ]
        }).items
    )

    assert len(request.items) == 2


def test_get_request_rejects_incomplete_or_oversized_line_ranges():
    with pytest.raises(ValidationError):
        KnowledgeGetRequest.model_validate({
            "items": [
                {
                    "reference": "definitions/systems/rag.md@0123456789ab",
                    "start_line": 4,
                }
            ]
        })
    with pytest.raises(ValidationError):
        KnowledgeGetRequest.model_validate({
            "items": [
                {
                    "reference": "definitions/systems/rag.md@0123456789ab",
                    "start_line": 1,
                    "end_line": 501,
                }
            ]
        })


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
