"""Contrato del lenguaje de expresiones de automatizaciones."""

from __future__ import annotations

import pytest
from typing import cast
from pydantic import BaseModel, Field

from src.addons.automations.domain.types import NodeEnvelope
from src.addons.automations.nodes.base import NodeBase
from src.addons.automations.runtime.contracts import NodeContext, NodeResult
from src.addons.automations.runtime.graph import GraphValidationError, compile_graph
from src.addons.automations.runtime.results import success
from src.addons.automations.runtime.expressions import (
    ExpressionEvaluationError,
    ExpressionSyntaxError,
    evaluate_template,
    function_catalog,
    resolve_config_expressions,
)


def envelope(
    data: list[dict[str, object]] | None = None,
    error: str | None = None,
) -> NodeEnvelope:
    return cast(NodeEnvelope, {"data": data or [], "error": error})


def test_resolves_nested_field_from_the_current_input_record() -> None:
    value = evaluate_template(
        "{{ $data.objeto.objeto2 }}",
        envelope([{"objeto": {"objeto2": "valor"}}]),
    )

    assert value == "valor"


def test_uses_explicit_index_when_input_has_multiple_records() -> None:
    value = evaluate_template(
        "{{ $data[1].precio }}",
        envelope([{"precio": 10}, {"precio": 25}]),
    )

    assert value == 25


def test_reports_ambiguous_shorthand_for_multiple_records() -> None:
    with pytest.raises(ExpressionEvaluationError, match="data_path_ambiguous"):
        evaluate_template("{{ $data.precio }}", envelope([{"precio": 10}, {"precio": 25}]))


def test_exposes_previous_error_to_error_handling_nodes() -> None:
    assert evaluate_template("{{ $error }}", envelope(error="HTTP failed")) == "HTTP failed"


def test_function_calls_are_limited_to_the_registered_catalog() -> None:
    assert evaluate_template(
        "{{ $functions.to_number($data.precio) }}",
        envelope([{"precio": "12.5"}]),
    ) == 12.5

    with pytest.raises(ExpressionEvaluationError, match="function_unknown"):
        evaluate_template("{{ $functions.open_file('secret') }}", envelope())


def test_mixed_template_is_rendered_as_text() -> None:
    assert evaluate_template(
        "Precio: {{ $data.precio }} USD",
        envelope([{"precio": 12.5}]),
    ) == "Precio: 12.5 USD"


def test_expression_only_template_preserves_native_json_type() -> None:
    assert evaluate_template(
        "{{ $data.payload }}",
        envelope([{"payload": {"ok": True}}]),
    ) == {"ok": True}


def test_syntax_rejects_python_and_javascript_escape_hatches() -> None:
    with pytest.raises(ExpressionSyntaxError):
        evaluate_template("{{ __import__('os') }}", envelope())
    with pytest.raises(ExpressionSyntaxError):
        evaluate_template("{{ $data.__class__ }}", envelope([{}]))


def test_resolves_expression_wrappers_recursively_without_touching_literals() -> None:
    config = {
        "url": {"$expression": "https://example.test/{{ $data.path }}"},
        "timeout": {"$expression": "{{ $data.timeout }}"},
        "headers": {"literal": "{{ not an expression }}"},
    }

    resolved = resolve_config_expressions(
        config,
        envelope([{"path": "orders", "timeout": 5}]),
    )

    assert resolved == {
        "url": "https://example.test/orders",
        "timeout": 5,
        "headers": {"literal": "{{ not an expression }}"},
    }


def test_missing_path_is_a_safe_evaluation_error() -> None:
    with pytest.raises(ExpressionEvaluationError, match="path_missing"):
        evaluate_template("{{ $data.missing }}", envelope([{}]))


def test_function_catalog_is_stable_for_editor_help() -> None:
    catalog = function_catalog()

    assert [item["name"] for item in catalog] == [
        "coalesce",
        "default",
        "length",
        "lower",
        "to_number",
        "to_string",
        "trim",
        "upper",
    ]


class _DynamicConfig(BaseModel):
    amount: int = Field(ge=1)


class _DynamicNode(NodeBase):
    type = "test_dynamic_expression"
    label = "Dynamic expression test"
    config = _DynamicConfig

    async def run(self, context: NodeContext, envelope: NodeEnvelope) -> NodeResult:
        return success(
            {"data": [{"amount": context["config"]["amount"]}], "error": None}
        )


@pytest.mark.asyncio
async def test_node_resolves_a_dynamic_value_before_schema_validation() -> None:
    context: NodeContext = {
        "config": {"amount": {"$expression": "{{ $data.amount }}"}},
        "mode": "test",
        "automation_id": "a-1",
        "version_id": "v-1",
        "execution_id": "e-1",
        "allowed_ports": ["output", "error"],
    }

    result = await _DynamicNode().execute(context, envelope([{"amount": 7}]))

    assert result["error_type"] is None
    assert result["envelope"]["data"] == [{"amount": 7}]


def test_graph_rejects_invalid_expression_templates_before_execution(components: None) -> None:
    with pytest.raises(GraphValidationError, match="expression_invalid"):
        compile_graph(
            {
                "schema_version": 1,
                "nodes": [
                    {
                        "id": "n1",
                        "type": "delay",
                        "config": {"seconds": {"$expression": "{{ $data."}},
                    }
                ],
                "edges": [],
            }
        )
