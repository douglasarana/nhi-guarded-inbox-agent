import httpx
import pytest

import json

from gateway.graph import GraphError, GraphReader, GraphSender


class FakeTokenProvider:
    def get_token(self) -> str:
        return "tok"


def _reader(handler):
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GraphReader(FakeTokenProvider(), "quotes@dialcleaning.onmicrosoft.com", client)


def test_latest_message_request_and_parse():
    seen = []
    message = {
        "subject": "Quote request",
        "from": {"emailAddress": {"name": "Ana", "address": "ana@example.com"}},
        "receivedDateTime": "2026-12-12T10:00:00Z",
    }

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"value": [message]})

    assert _reader(handler).latest_message() == message

    request = seen[0]
    assert request.method == "GET"
    assert request.url.host == "graph.microsoft.com"
    assert request.url.path == "/v1.0/users/quotes@dialcleaning.onmicrosoft.com/mailFolders/inbox/messages"
    assert dict(request.url.params) == {
        "$top": "1",
        "$orderby": "receivedDateTime desc",
        "$select": "id,subject,from,receivedDateTime,internetMessageId,webLink",
    }
    assert request.headers["Authorization"] == "Bearer tok"
    assert "Prefer" not in request.headers


def test_latest_message_with_body_asks_for_text():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"value": []})

    _reader(handler).latest_message(include_body=True)
    assert seen[0].url.params["$select"] == "id,subject,from,receivedDateTime,internetMessageId,webLink,body"
    assert seen[0].headers["Prefer"] == 'outlook.body-content-type="text"'


def test_error_includes_status_and_code_only():
    def handler(request):
        return httpx.Response(403, json={"error": {"code": "ErrorAccessDenied", "message": "Access is denied."}})

    with pytest.raises(GraphError) as exc:
        _reader(handler).latest_message()
    assert str(exc.value) == "403 ErrorAccessDenied: Access is denied."
    assert "tok" not in str(exc.value)


def test_recent_messages_returns_oldest_first():
    seen = []
    newest = {"internetMessageId": "<2@x>", "receivedDateTime": "2026-12-18T10:05:00Z"}
    oldest = {"internetMessageId": "<1@x>", "receivedDateTime": "2026-12-18T10:00:00Z"}

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"value": [newest, oldest]})

    assert _reader(handler).recent_messages(10, include_body=True) == [oldest, newest]
    assert seen[0].url.params["$top"] == "10"
    assert seen[0].url.params["$select"].endswith(",body")


def test_reply_goes_to_the_stored_sender_from_quotes_mailbox():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(202)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    GraphSender(FakeTokenProvider(), "quotes@dialcleaning.onmicrosoft.com", client).reply("AAMk/a+b=", "ana@acme.example", "Hi <b>Ana</b>,\n\nThanks")
    request = seen[0]
    assert request.method == "POST"
    assert request.url.raw_path == b"/v1.0/users/quotes@dialcleaning.onmicrosoft.com/messages/AAMk%2Fa%2Bb%3D/reply"
    assert json.loads(request.content) == {
        "message": {"toRecipients": [{"emailAddress": {"address": "ana@acme.example"}}]},
        "comment": "Hi &lt;b&gt;Ana&lt;/b&gt;,<br><br>Thanks",
    }


def test_reply_error_raises_graph_error():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, json={"error": {"code": "ErrorAccessDenied"}})))
    with pytest.raises(GraphError, match="403 ErrorAccessDenied"):
        GraphSender(FakeTokenProvider(), "quotes@x", client).reply("id", "a@b", "Hi")
