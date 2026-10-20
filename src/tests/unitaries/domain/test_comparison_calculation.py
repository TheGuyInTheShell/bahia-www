from datetime import date
from decimal import Decimal

import pytest

from src.domain.schemas.decorators import ComparisonTransformSpec
from src.domain.services.comparison_calculation import (
    ComparisonCalculationService,
    ComparisonInput,
)


def _spec(steps: list[object]) -> ComparisonTransformSpec:
    return ComparisonTransformSpec.model_validate(
        {"schema": "comparison-transform@1", "steps": steps}
    )


def test_comparison_operations_are_ordered():
    service = ComparisonCalculationService()
    offer_then_tax = _spec([
            {"op": "offer", "percentage": "10"},
            {"op": "tax", "percentage": "16"},
        ])
    tax_then_offer = _spec([
            {"op": "tax", "percentage": "16"},
            {"op": "offer", "percentage": "10"},
        ])

    first = service.apply(ComparisonInput(amount=Decimal("100")), offer_then_tax)
    second = service.apply(ComparisonInput(amount=Decimal("100")), tax_then_offer)

    assert first.value == Decimal("104.4")
    assert second.value == Decimal("104.4")
    assert first.trace != []


def test_comparison_rate_resolution_requires_a_rate_for_automatic_conversion():
    service = ComparisonCalculationService()
    spec = _spec([
            {"op": "currency_conversion", "target_currency": "EUR", "rate_mode": "automatic"}
        ])

    with pytest.raises(ValueError, match="rate"):
        service.apply(ComparisonInput(amount=Decimal("10")), spec)


def test_comparison_aggregation_is_additive():
    service = ComparisonCalculationService()
    result = service.aggregate([Decimal("2.50"), Decimal("3.10")])
    assert result == Decimal("5.60")


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        ({"op": "percentage", "value": "50"}, Decimal("50")),
        ({"op": "addition", "value": "5"}, Decimal("105")),
        ({"op": "subtraction", "value": "5"}, Decimal("95")),
        ({"op": "multiplication", "factor": "2"}, Decimal("200")),
        ({"op": "division", "divisor": "2"}, Decimal("50")),
        ({"op": "offer", "percentage": "10"}, Decimal("90")),
        ({"op": "tax", "percentage": "10"}, Decimal("110")),
        ({"op": "margin", "percentage": "10"}, Decimal("110")),
        ({"op": "amortization", "periods": 2, "residual_percentage": "0"}, Decimal("50")),
    ],
)
def test_supported_comparison_operations(step, expected):
    result = ComparisonCalculationService().apply(
        ComparisonInput(amount=Decimal("100")),
        _spec([step]),
    )
    assert result.value == expected


def test_manual_and_automatic_currency_conversion_are_reproducible():
    service = ComparisonCalculationService()
    manual = _spec([
            {
                "op": "currency_conversion",
                "target_currency": "EUR",
                "rate_mode": "manual",
                "rate": "0.92",
                "effective_date": date(2026, 10, 4),
            }
        ])
    automatic = _spec([{"op": "currency_conversion", "target_currency": "EUR", "rate_mode": "automatic"}])
    assert service.apply(ComparisonInput(amount=Decimal("10")), manual).value == Decimal("9.20")
    assert service.apply(ComparisonInput(amount=Decimal("10")), automatic, rates={"EUR": Decimal("0.92")}).value == Decimal("9.20")
