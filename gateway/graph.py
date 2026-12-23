from typing import Protocol
from urllib.parse import quote

import httpx

GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"


class TokenProvider(Protocol):
    def get_token(self) -> str: ...


class GraphError(Exception):
    pass


class GraphReader:
    def __init__(self, token_provider: TokenProvider, mailbox: str, client: httpx.Client):
        self._token_provider = token_provider
        self._mailbox = mailbox
        self._client = client

    def latest_message(self, include_body: bool = False) -> dict | None:
        messages = self.recent_messages(1, include_body)
        return messages[0] if messages else None

    def recent_messages(self, limit: int, include_body: bool = False) -> list[dict]:
        fields = "id,subject,from,receivedDateTime,internetMessageId,webLink"
        headers = {"Authorization": f"Bearer {self._token_provider.get_token()}"}
        if include_body:
            fields += ",body"
            headers["Prefer"] = 'outlook.body-content-type="text"'
        response = self._client.get(
            f"{GRAPH_BASE_URL}/users/{quote(self._mailbox, safe='@')}/messages",
            params={"$top": str(limit), "$orderby": "receivedDateTime desc", "$select": fields},
            headers=headers,
        )
        if response.is_error:
            raise GraphError(_describe_error(response))
        return list(reversed(response.json().get("value", [])))


def _describe_error(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
    except ValueError:
        error = {}
    code = error.get("code") or "unknown_error"
    parts = [f"{response.status_code} {code}", error.get("message") or ""]
    return ": ".join(part for part in parts if part)
