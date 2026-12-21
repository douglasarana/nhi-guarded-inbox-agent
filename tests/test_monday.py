import json

import httpx
import pytest

from gateway.monday import MondayClient, MondayError
from gateway.policy import PolicyError

LINK = "https://outlook.office365.com/owa/?ItemID=AAMk%2Fx&exvsurl=1&viewmodel=ReadMessageItem"


def _client(handler):
    return MondayClient("monday-token", httpx.Client(transport=httpx.MockTransport(handler)))


def test_create_task_on_allowed_board():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": {"create_item": {"id": "987"}}})

    item_id = _client(handler).create_task(
        "disputes_billing", "Invoice\nwrong" + "x" * 300, "<a@x>", "Charged twice", LINK
    )

    assert item_id == "987"
    request = seen[0]
    assert str(request.url) == "https://api.monday.com/v2"
    assert request.headers["Authorization"] == "monday-token"
    variables = json.loads(request.content)["variables"]
    assert variables["board"] == "18443555766"
    assert variables["name"].startswith("Invoice wrong")
    assert len(variables["name"]) == 255
    assert json.loads(variables["values"]) == {
        "text_mma5wa7x": "a@x",
        "long_text_mma5awck": {"text": "Charged twice"},
        "color_mma5m0n4": {"label": "Critical"},
        "link_mma8325d": {"url": LINK, "text": "Open email"},
    }


def test_untrusted_link_is_dropped():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"data": {"create_item": {"id": "1"}}})

    _client(handler).create_task("sales_quotes", "Quote", "<a@x>", "", "https://evil.example/owa")

    assert "link_mma6ez9" not in json.loads(json.loads(seen[0].content)["variables"]["values"])


def test_disallowed_board_sends_nothing():
    def handler(request):
        raise AssertionError("no request expected")

    with pytest.raises(PolicyError):
        _client(handler).create_task("jml", "Offboard user", "<a@x>", "", None)


def test_graphql_error_raises():
    def handler(request):
        return httpx.Response(200, json={"errors": [{"message": "Column not found"}]})

    with pytest.raises(MondayError, match="Column not found"):
        _client(handler).create_task("sales_quotes", "Quote", "<a@x>", "", None)


def test_http_error_reports_status_only():
    def handler(request):
        return httpx.Response(401, text="token monday-token invalid")

    with pytest.raises(MondayError) as exc:
        _client(handler).create_task("sales_quotes", "Quote", "<a@x>", "", None)
    assert str(exc.value) == "HTTP 401"
