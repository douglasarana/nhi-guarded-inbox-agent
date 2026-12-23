import json

import httpx
import pytest

from gateway.slack import SlackError, SlackNotifier

MESSAGE = {
    "subject": "<!channel> urgent\n<https://evil.example|click>",
    "from": {"emailAddress": {"name": "X", "address": "<@U123>@example.com"}},
    "receivedDateTime": "2026-12-18T10:00:00Z",
    "internetMessageId": "<a@x>",
    "webLink": "https://outlook.office365.com/owa/?ItemID=AAMk&viewmodel=ReadMessageItem",
}


def _notifier(handler):
    return SlackNotifier("xoxb-secret", "C0D02E0HCEL", httpx.Client(transport=httpx.MockTransport(handler)))


def _post(message, response=None):
    seen = []

    def handler(request):
        seen.append(request)
        return response or httpx.Response(200, json={"ok": True})

    _notifier(handler).needs_review(message, "possible prompt injection")
    return seen[0]


def test_card_shows_email_data_only_as_plain_text():
    request = _post(MESSAGE)

    assert str(request.url) == "https://slack.com/api/chat.postMessage"
    assert request.headers["Authorization"] == "Bearer xoxb-secret"
    payload = json.loads(request.content)
    assert payload["channel"] == "C0D02E0HCEL"
    assert "<" not in payload["text"]
    header, section, link = payload["blocks"]
    assert header["text"]["type"] == "plain_text"
    assert "\n" not in header["text"]["text"]
    assert section["text"]["type"] == "plain_text"
    assert {field["type"] for field in section["fields"]} == {"plain_text"}
    assert link["text"] == {
        "type": "mrkdwn",
        "text": "<https://outlook.office365.com/owa/?ItemID=AAMk&amp;viewmodel=ReadMessageItem|Open email>",
    }


def test_untrusted_link_is_left_out():
    request = _post({**MESSAGE, "webLink": "https://evil.example/owa"})

    assert len(json.loads(request.content)["blocks"]) == 2


def test_link_cannot_change_its_text():
    request = _post({**MESSAGE, "webLink": "https://outlook.office365.com/owa/?a=1|Pay"})

    assert json.loads(request.content)["blocks"][2]["text"]["text"] == (
        "<https://outlook.office365.com/owa/?a=1%7CPay|Open email>"
    )


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(401, text="invalid_auth xoxb-secret"), "HTTP 401"),
        (httpx.Response(200, json={"ok": False, "error": "not_in_channel"}), "not_in_channel"),
    ],
)
def test_error_does_not_leak_token(response, error):
    with pytest.raises(SlackError) as exc:
        _post(MESSAGE, response)
    assert str(exc.value) == error


def test_draft_card_shows_email_data_as_plain_text_with_four_buttons():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "ts": "171.001"})

    draft = {"to_address": "<!channel>@x.example", "subject": MESSAGE["subject"], "body": "<@U123> hi"}
    assert _notifier(handler).draft_card("<a@x>", draft, MESSAGE["webLink"]) == "171.001"
    header, fields, body, link, actions = seen[0]["blocks"]
    assert body["text"] == {"type": "plain_text", "text": "<@U123> hi", "emoji": False}
    assert {field["type"] for field in fields["fields"]} == {"plain_text"}
    assert [b["action_id"] for b in actions["elements"]] == ["approve", "edit", "reject", "escalate"]
    assert {b["value"] for b in actions["elements"]} == {"<a@x>"}
    assert actions["elements"][0]["confirm"]["text"]["type"] == "plain_text"
