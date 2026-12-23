import httpx

from gateway.policy import email_link
from gateway.read_latest import printable

SLACK_API = "https://slack.com/api/"
MAX_HEADER_LENGTH = 150
MAX_FIELD_LENGTH = 200
MAX_ERROR_LENGTH = 100
MAX_BODY_LENGTH = 2000
EDIT_CALLBACK = "edit_draft"
ACTIONS = (
    ("approve", "Approve and send", "primary"),
    ("edit", "Edit", None),
    ("reject", "Reject", "danger"),
    ("escalate", "Escalate", None),
)


class SlackError(Exception):
    pass


def _plain(text: str) -> dict:
    return {"type": "plain_text", "text": text, "emoji": False}


def _field(name: str, value: object) -> dict:
    text = printable(value).strip()[:MAX_FIELD_LENGTH] or "-"
    return _plain(f"{name}: {text}")


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _link_block(web_link: object) -> list[dict]:
    link = email_link(web_link)
    if not link:
        return []
    url = _escape(link).replace("|", "%7C")
    return [{"type": "section", "text": {"type": "mrkdwn", "text": f"<{url}|Open email>"}}]


def _button(message_id: str, action: str, label: str, style: str | None, to_address: str) -> dict:
    button = {"type": "button", "action_id": action, "text": _plain(label), "value": message_id}
    if style:
        button["style"] = style
    if action == "approve":
        button["confirm"] = {
            "title": _plain("Send this reply?"),
            "text": _plain(f"It will be sent from quotes@ to {to_address[:MAX_FIELD_LENGTH]}."),
            "confirm": _plain("Send"),
            "deny": _plain("Cancel"),
        }
    return button


def draft_blocks(message_id: str, draft: dict, note: str | None = None, buttons: bool = True, web_link=None) -> list:
    subject = printable(draft.get("subject")).strip() or "(no subject)"
    blocks = [
        {"type": "header", "text": _plain(f"Reply draft: {subject}"[:MAX_HEADER_LENGTH])},
        {
            "type": "section",
            "fields": [_field("To", draft.get("to_address")), _field("Message-ID", message_id)],
        },
        {"type": "section", "text": _plain(printable(draft.get("body"))[:MAX_BODY_LENGTH] or "-")},
        *_link_block(web_link),
    ]
    if note:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": note}]})
    if buttons:
        to_address = printable(draft.get("to_address"))
        blocks.append(
            {
                "type": "actions",
                "block_id": "draft",
                "elements": [_button(message_id, *action, to_address) for action in ACTIONS],
            }
        )
    return blocks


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
            *_link_block(message.get("webLink")),
        ]
        self._post_message(_escape(title), blocks)

    def draft_card(self, message_id: str, draft: dict, web_link=None) -> str:
        blocks = draft_blocks(message_id, draft, web_link=web_link)
        return self._post_message(_escape(blocks[0]["text"]["text"]), blocks)

    def update_draft(self, ts: str, message_id: str, draft: dict, note: str, buttons: bool) -> None:
        blocks = draft_blocks(message_id, draft, note, buttons)
        self._call("chat.update", {"channel": self._channel, "ts": ts, "text": _escape(blocks[0]["text"]["text"]), "blocks": blocks})

    def reply_in_thread(self, ts: str, text: str) -> None:
        self._call("chat.postMessage", {"channel": self._channel, "thread_ts": ts, "text": text})

    def tell(self, user: str, text: str) -> None:
        self._call("chat.postEphemeral", {"channel": self._channel, "user": user, "text": text})

    def open_edit(self, trigger_id: str, message_id: str, body: str) -> None:
        view = {
            "type": "modal",
            "callback_id": EDIT_CALLBACK,
            "private_metadata": message_id,
            "title": _plain("Edit reply"),
            "submit": _plain("Save"),
            "close": _plain("Cancel"),
            "blocks": [
                {
                    "type": "input",
                    "block_id": "body",
                    "label": _plain("Reply"),
                    "element": {
                        "type": "plain_text_input",
                        "action_id": "body",
                        "multiline": True,
                        "max_length": MAX_BODY_LENGTH,
                        "initial_value": body,
                    },
                }
            ],
        }
        self._call("views.open", {"trigger_id": trigger_id, "view": view})

    def _post_message(self, text: str, blocks: list) -> str:
        payload = {"channel": self._channel, "text": text, "blocks": blocks, "unfurl_links": False, "unfurl_media": False}
        return self._call("chat.postMessage", payload).get("ts")

    def _call(self, method: str, payload: dict) -> dict:
        response = self._client.post(SLACK_API + method, json=payload, headers={"Authorization": f"Bearer {self._token}"})
        if response.is_error:
            raise SlackError(f"HTTP {response.status_code}")
        data = response.json()
        if not data.get("ok"):
            raise SlackError(printable(data.get("error"))[:MAX_ERROR_LENGTH] or "unknown_error")
        return data
