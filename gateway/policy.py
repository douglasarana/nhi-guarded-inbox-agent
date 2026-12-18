SALES_QUOTES = "sales_quotes"
DISPUTES_BILLING = "disputes_billing"

BOARDS = {
    SALES_QUOTES: {"id": 18443555760, "message_id": "text_mma5he7c", "summary": "long_text_mma56v7t"},
    DISPUTES_BILLING: {
        "id": 18443555766,
        "message_id": "text_mma5wa7x",
        "summary": "long_text_mma5awck",
        "priority": ("color_mm9xc44f", "Critical"),
    },
}

JML_BOARD_ID = 18443555773

ROUTES = {
    "external_new_quote": SALES_QUOTES,
    "external_schedule_change": SALES_QUOTES,
    "internal_sales_escalation": SALES_QUOTES,
    "external_billing_dispute": DISPUTES_BILLING,
}


class PolicyError(Exception):
    pass


def route(category: str) -> str | None:
    return ROUTES.get(category)


def allowed_board(board_key: str) -> dict:
    board = BOARDS.get(board_key)
    if board is None or board["id"] == JML_BOARD_ID:
        raise PolicyError(f"Board not allowed: {board_key}")
    return board
