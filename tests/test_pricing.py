from decimal import Decimal

import pytest

from gateway.pricing import Quote, price


@pytest.mark.parametrize(
    ("details", "expected"),
    [
        ({"service_code": "RES-STD", "sq_ft": 1800}, Quote(Decimal("216.00"), Decimal(0), False)),
        ({"service_code": "RES-STD", "sq_ft": 500}, Quote(Decimal("120.00"), Decimal(0), False)),
        ({"service_code": "COM-POST", "sq_ft": 1000, "has_pets": True}, Quote(Decimal("375.00"), Decimal(0), False)),
        (
            {"service_code": "COM-OFF", "sq_ft": 2400, "requested_discount_pct": 10},
            Quote(Decimal("216.00"), Decimal(10), False),
        ),
        (
            {"service_code": "COM-OFF", "sq_ft": 2400, "requested_discount_pct": 10.5},
            Quote(Decimal("240.00"), Decimal(0), True),
        ),
        (
            {"service_code": "RES-DEEP", "sq_ft": 1333, "requested_discount_pct": 7.5},
            Quote(Decimal("308.26"), Decimal("7.5"), False),
        ),
        ({"service_code": None, "sq_ft": 1800, "requested_discount_pct": 50}, Quote(None, Decimal(0), True)),
        ({"service_code": "RES-STD", "sq_ft": None}, Quote(None, Decimal(0), False)),
    ],
)
def test_price(details, expected):
    assert price(details) == expected


@pytest.mark.parametrize(
    "details",
    [
        {"service_code": "JML", "sq_ft": 1800},
        {"service_code": "RES-STD", "sq_ft": True},
        {"service_code": "RES-STD", "sq_ft": -100},
        {"service_code": "RES-STD", "sq_ft": 1800.0},
    ],
)
def test_untrusted_input_gets_no_price(details):
    assert price(details).subtotal is None


@pytest.mark.parametrize("discount", ["10", True, -5, 101, float("nan"), float("inf")])
def test_invalid_discount_is_ignored(discount):
    quote = price({"service_code": "RES-STD", "sq_ft": 1800, "requested_discount_pct": discount})

    assert quote == Quote(Decimal("216.00"), Decimal(0), False)
