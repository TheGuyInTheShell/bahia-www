from decimal import Decimal
import time
from uuid import uuid4

import pytest

from src.domain.schemas.decorators import BalanceAggregationSpec, BalanceContributionSpec
from src.domain.services.balance_calculation import (
    BalanceInput,
    BalanceCalculationService,
    ParentContribution,
)


def test_balance_contribution_applies_typed_steps_without_mutating_input():
    service = BalanceCalculationService()
    spec = BalanceContributionSpec.model_validate({
        "schema": "balance-contribution@1",
        "steps": [
            {"op": "percentage", "value": "90"},
            {"op": "waste", "percentage": "10"},
        ],
    })
    source = BalanceInput(quantity=Decimal("100"), available=Decimal("80"))

    result = service.evaluate_contribution(source, spec)

    assert result.value == Decimal("64.80")
    assert source.available == Decimal("80")
    assert [step["op"] for step in result.trace] == ["percentage", "waste"]


@pytest.mark.parametrize(
    ("operation", "expected"),
    [("min", Decimal("3")), ("sum", Decimal("8")), ("max", Decimal("5"))],
)
def test_balance_aggregation_supports_initial_operations(operation, expected):
    service = BalanceCalculationService()
    contributions = [
        ParentContribution(parent_value_id=uuid4(), value=Decimal("3")),
        ParentContribution(parent_value_id=uuid4(), value=Decimal("5")),
    ]

    result = service.aggregate(
        contributions,
        BalanceAggregationSpec(schema="balance-aggregation@1", operation=operation),
    )

    assert result.value == expected


def test_fallback_ignores_unavailable_contributions_and_preserves_zero():
    service = BalanceCalculationService()
    first, second = uuid4(), uuid4()
    result = service.aggregate(
        [
            ParentContribution(parent_value_id=first, value=None),
            ParentContribution(parent_value_id=second, value=Decimal("0")),
        ],
        BalanceAggregationSpec(
            schema="balance-aggregation@1",
            operation="fallback",
            fallback_parent_value_ids=[first, second],
        ),
    )

    assert result.value == Decimal("0")
    assert result.status == "valid"


def test_aggregation_normalizes_each_parent_by_required_output_quantity():
    service = BalanceCalculationService()
    result = service.aggregate(
        [
            ParentContribution(parent_value_id=uuid4(), value=Decimal("8"), required_quantity_per_output=Decimal("2")),
            ParentContribution(parent_value_id=uuid4(), value=Decimal("11"), required_quantity_per_output=Decimal("1")),
        ],
        BalanceAggregationSpec(schema="balance-aggregation@1", operation="min"),
    )
    assert result.value == Decimal("4")


def test_aggregation_rejects_non_positive_required_output_quantity():
    service = BalanceCalculationService()
    contribution = ParentContribution(
        parent_value_id=uuid4(),
        value=Decimal("8"),
        required_quantity_per_output=Decimal("0"),
    )

    with pytest.raises(ValueError, match="required quantity per output"):
        service.aggregate(
            [contribution],
            BalanceAggregationSpec(schema="balance-aggregation@1", operation="min"),
        )


def test_cycle_validation_rejects_self_and_indirect_cycles():
    service = BalanceCalculationService()
    child, parent, grandparent = uuid4(), uuid4(), uuid4()

    with pytest.raises(ValueError, match="cycle"):
        service.validate_graph(child, {child: [parent], parent: [grandparent], grandparent: [child]})


def test_balance_calculation_with_fifty_direct_parents_stays_under_100ms():
    service = BalanceCalculationService()
    contributions = [
        ParentContribution(
            parent_value_id=uuid4(),
            value=Decimal(index + 1),
            required_quantity_per_output=Decimal("2"),
        )
        for index in range(50)
    ]
    aggregation = BalanceAggregationSpec(schema="balance-aggregation@1", operation="sum")
    samples = []

    for _ in range(25):
        started = time.perf_counter()
        result = service.aggregate(contributions, aggregation)
        samples.append(time.perf_counter() - started)
        assert result.value == Decimal("637")

    p95 = sorted(samples)[23]
    assert p95 <= 0.100, f"50-parent calculation p95 was {p95 * 1000:.2f} ms"
