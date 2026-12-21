import json

import httpx
import pytest

from gateway.discord import DiscordError, DiscordNotifier

WEBHOOK = "https://discord.com/api/webhooks/1/secret-token"
MESSAGE = {
    "subject": "@everyone urgent\n[click](https://evil.example)",
    "from": {"emailAddress": {"name": "X", "address": "a`b@example.com"}},
    "receivedDateTime": "2026-12-18T10:00:00Z",
    "internetMessageId": "<a@x>",
    "webLink": "https://outlook.office365.com/owa/?ItemID=AAMk&viewmodel=ReadMessageItem",
}


def _notifier(handler):
    return DiscordNotifier(WEBHOOK, httpx.Client(transport=httpx.MockTransport(handler)))


def test_card_cannot_mention_and_neutralizes_backticks():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(204)

    _notifier(handler).needs_review(MESSAGE, "possible prompt injection")

    assert str(seen[0].url) == WEBHOOK
    payload = json.loads(seen[0].content)
    assert payload["allowed_mentions"] == {"parse": []}
    assert "content" not in payload
    embed = payload["embeds"][0]
    assert "\n" not in embed["title"]
    assert embed["url"] == MESSAGE["webLink"]
    assert embed["description"].startswith("Reason: possible prompt injection.")
    assert {field["name"]: field["value"] for field in embed["fields"]} == {
        "From": "`a'b@example.com`",
        "Received": "`2026-12-18T10:00:00Z`",
        "Message-ID": "`<a@x>`",
    }


def test_untrusted_link_is_left_out():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(204)

    _notifier(handler).needs_review({**MESSAGE, "webLink": "https://evil.example/owa"}, "x")

    assert "url" not in json.loads(seen[0].content)["embeds"][0]


def test_error_does_not_leak_webhook_url():
    def handler(request):
        return httpx.Response(404, text="Unknown Webhook")

    with pytest.raises(DiscordError) as exc:
        _notifier(handler).needs_review(MESSAGE, "x")
    assert str(exc.value) == "HTTP 404"
