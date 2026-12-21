import json

import httpx

from gateway.policy import allowed_board, email_link
from gateway.read_latest import printable

MONDAY_URL = "https://api.monday.com/v2"
MAX_NAME_LENGTH = 255
MAX_ERROR_LENGTH = 300

CREATE_ITEM = (
    "mutation ($board: ID!, $name: String!, $values: JSON!) "
    "{ create_item (board_id: $board, item_name: $name, column_values: $values) { id } }"
)


class MondayError(Exception):
    pass


def monday_message_id(message_id: str) -> str:
    return message_id.strip().removeprefix("<").removesuffix(">")


class MondayClient:
    def __init__(self, token: str, client: httpx.Client):
        self._token = token
        self._client = client

    def create_task(self, board_key: str, name: str, message_id: str, summary: str, web_link: object) -> str:
        board = allowed_board(board_key)
        values = {board["message_id"]: monday_message_id(message_id), board["summary"]: {"text": summary}}
        link = email_link(web_link)
        if link:
            values[board["link"]] = {"url": link, "text": "Open email"}
        if "priority" in board:
            column, label = board["priority"]
            values[column] = {"label": label}
        variables = {
            "board": str(board["id"]),
            "name": printable(name).strip()[:MAX_NAME_LENGTH] or "(no subject)",
            "values": json.dumps(values),
        }
        response = self._client.post(
            MONDAY_URL,
            json={"query": CREATE_ITEM, "variables": variables},
            headers={"Authorization": self._token},
        )
        if response.is_error:
            raise MondayError(f"HTTP {response.status_code}")
        data = response.json()
        if data.get("errors"):
            message = printable((data["errors"][0] or {}).get("message"))
            raise MondayError(message[:MAX_ERROR_LENGTH] or "unknown_error")
        return data["data"]["create_item"]["id"]
