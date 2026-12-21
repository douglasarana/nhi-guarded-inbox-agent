import httpx

from gateway.policy import email_link
from gateway.read_latest import printable

SLACK_URL = "https://slack.com/api/chat.postMessage"
MAX_HEADER_LENGTH = 150
MAX_FIELD_LENGTH = 200
MAX_ERROR_LENGTH = 100


class SlackError(Exception):
    pass


def _plain(text: str) -> dict:
    return {"type": "plain_text", "text": text, "emoji": False}


def _field(name: str, value: object) -> dict:
    text = printable(value).strip()[:MAX_FIELD_LENGTH] or "-"
    return _plain(f"{name}: {text}")


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class SlackNotifier:
    def __init__(self, token: str, channel: str, client: httpx.Client):
        self._token = token
        self._channel = channel
        self._client = client

    def needs_review(self, message: dict, reason: str) -> None:
        sender = ((message.get("from") or {}).get("emailAddress") or {}).get("address")
        subject = printable(message.get("subject")).strip() or "(no subject)"
        title = f"Needs review: {subject}"[:MAX_HEADER_LENGTH]
        blocks = [
            {"type": "header", "text": _plain(title)},
            {
                "type": "section",
                "text": _plain(f"Reason: {reason}. Review this email in quotes@."),
                "fields": [
                    _field("From", sender),
                    _field("Received", message.get("receivedDateTime")),
                    _field("Message-ID", message.get("internetMessageId")),
                ],
            },
        ]
        link = email_link(message.get("webLink"))
        if link:
            url = _escape(link).replace("|", "%7C")
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f"<{url}|Open email>"}})
        payload = {
            "channel": self._channel,
            "text": _escape(title),
            "blocks": blocks,
            "unfurl_links": False,
            "unfurl_media": False,
        }
        response = self._client.post(SLACK_URL, json=payload, headers={"Authorization": f"Bearer {self._token}"})
        if response.is_error:
            raise SlackError(f"HTTP {response.status_code}")
        data = response.json()
        if not data.get("ok"):
            raise SlackError(printable(data.get("error"))[:MAX_ERROR_LENGTH] or "unknown_error")
