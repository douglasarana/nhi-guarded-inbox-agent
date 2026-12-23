import json

import httpx

from gateway.policy import BOARDS, allowed_board, email_link
from gateway.pricing import RATES, price, valid_sq_ft
from gateway.read_latest import printable

MONDAY_URL = "https://api.monday.com/v2"
API_VERSION = "2026-10"
MAX_NAME_LENGTH = 255
MAX_EMAIL_LENGTH = 254
MAX_ERROR_LENGTH = 300

CREATE_ITEM = (
    "mutation ($board: ID!, $name: String!, $values: JSON!) "
    "{ create_item (board_id: $board, item_name: $name, column_values: $values) { id } }"
)


FIND_ITEM = (
    "query ($board: ID!, $column: String!, $value: String!) "
    "{ items_page_by_column_values (limit: 1, board_id: $board, "
    "columns: [{column_id: $column, column_values: [$value]}]) { items { id } } }"
)


class MondayError(Exception):
    pass


def monday_message_id(message_id: str) -> str:
    return message_id.strip().removeprefix("<").removesuffix(">")


def column_values(board: dict, message: dict, result: dict) -> dict:
    values = {
        board["message_id"]: monday_message_id(message["internetMessageId"]),
        board["summary"]: {"text": result.get("summary") or ""},
    }
    status_column, status = board["status"]
    values[status_column] = {"label": status}
    priority_column, priorities = board["priority"]
    if result["category"] in priorities:
        values[priority_column] = {"label": priorities[result["category"]]}
    link = email_link(message.get("webLink"))
    if link:
        values[board["link"]] = {"url": link, "text": "Open email"}
    sender = printable(((message.get("from") or {}).get("emailAddress") or {}).get("address")).strip()
    if "@" in sender and " " not in sender and len(sender) <= MAX_EMAIL_LENGTH:
        values[board["sender"]] = sender
    details = result.get("details") or {}
    sq_ft = valid_sq_ft(details.get("sq_ft"))
    if "sq_ft" in board and sq_ft:
        values[board["sq_ft"]] = str(sq_ft)
    service_code = details.get("service_code")
    if "service_code" in board and service_code in RATES:
        values[board["service_code"]] = {"labels": [service_code]}
    if "subtotal" in board and result["category"] == "external_new_quote":
        quote = price(details)
        if quote.needs_approval:
            values[status_column] = {"label": board["approval_status"]}
        if quote.subtotal is not None or quote.needs_approval:
            values[board["discount_pct"]] = format(quote.discount_pct, "f")
        if quote.subtotal is not None:
            values[board["subtotal"]] = format(quote.subtotal, "f")
    return values


class MondayClient:
    def __init__(self, token: str, client: httpx.Client):
        self._token = token
        self._client = client

    def create_task(self, board_key: str, message: dict, result: dict) -> str:
        board = allowed_board(board_key)
        values = column_values(board, message, result)
        variables = {
            "board": str(board["id"]),
            "name": printable(message.get("subject")).strip()[:MAX_NAME_LENGTH] or "(no subject)",
            "values": json.dumps(values),
        }
        return self._post(CREATE_ITEM, variables)["create_item"]["id"]

    def find_item(self, message_id: str) -> tuple[str, str] | None:
        for board_key in BOARDS:
            board = allowed_board(board_key)
            value = monday_message_id(message_id)
            variables = {"board": str(board["id"]), "column": board["message_id"], "value": value}
            items = self._post(FIND_ITEM, variables)["items_page_by_column_values"]["items"]
            if items:
                return board_key, items[0]["id"]
        return None

    def _post(self, query: str, variables: dict) -> dict:
        response = self._client.post(
            MONDAY_URL,
            json={"query": query, "variables": variables},
            headers={"Authorization": self._token, "API-Version": API_VERSION},
        )
        if response.is_error:
            raise MondayError(f"HTTP {response.status_code}")
        data = response.json()
        if data.get("errors"):
            message = printable((data["errors"][0] or {}).get("message"))
            raise MondayError(message[:MAX_ERROR_LENGTH] or "unknown_error")
        return data["data"]
