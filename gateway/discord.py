import httpx

from gateway.policy import email_link
from gateway.read_latest import printable

MAX_TITLE_LENGTH = 200
MAX_FIELD_LENGTH = 200


class DiscordError(Exception):
    pass


def _code(value: object) -> str:
    text = printable(value).replace("`", "'").strip()[:MAX_FIELD_LENGTH]
    return f"`{text}`" if text else "-"


class DiscordNotifier:
    def __init__(self, webhook_url: str, client: httpx.Client):
        self._webhook_url = webhook_url
        self._client = client

    def needs_review(self, message: dict, reason: str) -> None:
        sender = ((message.get("from") or {}).get("emailAddress") or {}).get("address")
        subject = printable(message.get("subject")).strip()[:MAX_TITLE_LENGTH] or "(no subject)"
        embed = {
            "title": f"Needs review: {subject}",
            "description": f"Reason: {reason}. Review this email in quotes@.",
            "fields": [
                {"name": "From", "value": _code(sender)},
                {"name": "Received", "value": _code(message.get("receivedDateTime"))},
                {"name": "Message-ID", "value": _code(message.get("internetMessageId"))},
            ],
        }
        link = email_link(message.get("webLink"))
        if link:
            embed["url"] = link
        payload = {"allowed_mentions": {"parse": []}, "embeds": [embed]}
        response = self._client.post(self._webhook_url, json=payload)
        if response.is_error:
            raise DiscordError(f"HTTP {response.status_code}")
