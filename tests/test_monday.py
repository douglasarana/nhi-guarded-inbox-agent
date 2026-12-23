import json

import httpx
import pytest

from gateway.monday import MondayClient, MondayError
from gateway.policy import PolicyError

LINK = "https://outlook.office365.com/owa/?ItemID=AAMk%2Fx&exvsurl=1&viewmodel=ReadMessageItem"
MESSAGE = {
    "internetMessageId": "<a@x>",
    "subject": "Quote",
    "from": {"emailAddress": {"address": "jane@maple.example"}},
    "webLink": LINK,
}
DETAILS = {"sq_ft": 1800, "service_code": "RES-STD"}


def _client(handler):
    return MondayClient("monday-token", httpx.Client(transport=httpx.MockTransport(handler)))


def _values(board_key, message, result):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": {"create_item": {"id": "1"}}})

    _client(handler).create_task(board_key, message, result)
    return json.loads(json.loads(seen[0].content)["variables"]["values"])


def test_create_task_on_allowed_board():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": {"create_item": {"id": "987"}}})

    message = {**MESSAGE, "subject": "Invoice\nwrong" + "x" * 300}
    result = {"category": "external_billing_dispute", "summary": "Charged twice", "details": {}}
    item_id = _client(handler).create_task("disputes_billing", message, result)

    assert item_id == "987"
    request = seen[0]
    assert str(request.url) == "https://api.monday.com/v2"
    assert request.headers["Authorization"] == "monday-token"
    assert request.headers["API-Version"] == "2026-10"
    variables = json.loads(request.content)["variables"]
    assert variables["board"] == "18443555766"
    assert variables["name"].startswith("Invoice wrong")
    assert len(variables["name"]) == 255
    assert json.loads(variables["values"]) == {
        "text_mma5wa7x": "a@x",
        "long_text_mma5awck": {"text": "Charged twice"},
        "color_mm9xc44f": {"label": "Open"},
        "color_mma5m0n4": {"label": "Critical"},
        "link_mma8325d": {"url": LINK, "text": "Open email"},
        "text_mm9x6jcb": "jane@maple.example",
    }


def test_new_quote_fills_details():
    values = _values("sales_quotes", MESSAGE, {"category": "external_new_quote", "summary": "s", "details": DETAILS})

    assert values == {
        "text_mma5he7c": "a@x",
        "long_text_mma56v7t": {"text": "s"},
        "color_mm9xds9": {"label": "New"},
        "link_mma6ez9": {"url": LINK, "text": "Open email"},
        "text_mm9xz575": "jane@maple.example",
        "numeric_mm9xw4p8": "1800",
        "dropdown_mm9xp9x4": {"labels": ["RES-STD"]},
        "numeric_mm9x4enq": "0",
        "numeric_mm9x3vcr": "216.00",
    }


def test_large_discount_waits_for_manager():
    details = {**DETAILS, "requested_discount_pct": 40}
    values = _values("sales_quotes", MESSAGE, {"category": "external_new_quote", "details": details})

    assert values["color_mm9xds9"] == {"label": "Manager Approval Required"}
    assert values["numeric_mm9x4enq"] == "0"
    assert values["numeric_mm9x3vcr"] == "216.00"


def test_sales_escalation_is_high_priority():
    values = _values("sales_quotes", MESSAGE, {"category": "internal_sales_escalation", "details": {}})

    assert values["color_mm9xypzc"] == {"label": "High"}


@pytest.mark.parametrize(
    ("message", "details"),
    [
        ({**MESSAGE, "webLink": "https://evil.example/owa", "from": None}, {"sq_ft": 0, "service_code": "JML"}),
        ({**MESSAGE, "webLink": None, "from": {"emailAddress": {"address": "no-at-sign"}}}, {"sq_ft": True}),
        ({**MESSAGE, "webLink": None, "from": {"emailAddress": {"address": "a b@x"}}}, {"sq_ft": "1800"}),
        ({**MESSAGE, "webLink": None, "from": {}}, {"sq_ft": -5, "service_code": "res-std"}),
    ],
)
def test_untrusted_values_are_left_out(message, details):
    values = _values("sales_quotes", message, {"category": "external_new_quote", "details": details})

    assert set(values) == {"text_mma5he7c", "long_text_mma56v7t", "color_mm9xds9"}


def test_disallowed_board_sends_nothing():
    def handler(request):
        raise AssertionError("no request expected")

    with pytest.raises(PolicyError):
        _client(handler).create_task("jml", MESSAGE, {"category": "external_new_quote"})


def test_graphql_error_raises():
    def handler(request):
        return httpx.Response(200, json={"errors": [{"message": "Column not found"}]})

    with pytest.raises(MondayError, match="Column not found"):
        _client(handler).create_task("sales_quotes", MESSAGE, {"category": "external_new_quote"})


def test_http_error_reports_status_only():
    def handler(request):
        return httpx.Response(401, text="token monday-token invalid")

    with pytest.raises(MondayError) as exc:
        _client(handler).create_task("sales_quotes", MESSAGE, {"category": "external_new_quote"})
    assert str(exc.value) == "HTTP 401"


def test_find_item_searches_each_allowed_board_by_message_id():
    seen = []

    def handler(request):
        variables = json.loads(request.content)["variables"]
        seen.append(variables)
        items = [{"id": "55"}] if variables["board"] == "18443555766" else []
        return httpx.Response(200, json={"data": {"items_page_by_column_values": {"items": items}}})

    assert _client(handler).find_item("<a@x>") == ("disputes_billing", "55")
    assert seen == [
        {"board": "18443555760", "column": "text_mma5he7c", "value": "a@x"},
        {"board": "18443555766", "column": "text_mma5wa7x", "value": "a@x"},
    ]


def test_find_item_returns_none_when_missing():
    def handler(request):
        return httpx.Response(200, json={"data": {"items_page_by_column_values": {"items": []}}})

    assert _client(handler).find_item("<a@x>") is None
