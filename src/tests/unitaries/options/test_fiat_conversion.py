from decimal import Decimal

from src.domain.services.fiat_conversion import convert_amount


def test_convert_amount_uses_direct_rate():
    assert convert_amount(Decimal("10"), Decimal("1"), Decimal("900")) == Decimal("9000")


def test_convert_amount_uses_inverse_rate():
    assert convert_amount(
        Decimal("900"), Decimal("1"), Decimal("900"), inverse=True
    ) == Decimal("1")
