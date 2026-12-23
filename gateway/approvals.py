import logging
import re

from slack_sdk.socket_mode import SocketModeClient
from slack_sdk.socket_mode.response import SocketModeResponse
from slack_sdk.web import WebClient

from gateway.config import ConfigError
from gateway.graph import GraphError
from gateway.read_latest import printable
from gateway.slack import EDIT_CALLBACK, MAX_BODY_LENGTH

USER_ID = re.compile(r"^[UW][A-Z0-9]{2,}$")
GROUP_ID = re.compile(r"^S[A-Z0-9]{2,}$")
DECISIONS = {"approve": "approved", "reject": "rejected", "escalate": "escalated"}
MAX_AUDIT_LENGTH = 200
MAX_DETAIL_LENGTH = 120

log = logging.getLogger("gateway.approvals")


def _errors(text: str) -> dict:
    return {"response_action": "errors", "errors": {"body": text}}


class Approvals:
    def __init__(self, open_store, slack, sender, approvers, channel: str, escalate_to: str):
        if not isinstance(approvers, list) or not approvers or not all(USER_ID.match(str(a)) for a in approvers):
            raise ConfigError("[slack] approvers must be a non-empty list of Slack user IDs")
        if GROUP_ID.match(escalate_to):
            self._mention = f"<!subteam^{escalate_to}>"
        elif USER_ID.match(escalate_to):
            self._mention = f"<@{escalate_to}>"
        else:
            raise ConfigError("[slack] escalate_to must be a Slack user or user group ID")
        self._open_store = open_store
        self._slack = slack
        self._sender = sender
        self._approvers = frozenset(approvers)
        self._channel = channel

    def handle(self, payload: dict) -> dict | None:
        user = (payload.get("user") or {}).get("id")
        if payload.get("type") == "block_actions":
            action = (payload.get("actions") or [{}])[0]
            channel = (payload.get("channel") or {}).get("id")
            self._action(user, channel, action.get("action_id"), action.get("value"), payload.get("trigger_id"))
            return None
        view = payload.get("view") or {}
        if payload.get("type") == "view_submission" and view.get("callback_id") == EDIT_CALLBACK:
            return self._edit(user, view)
        return None

    def _action(self, user, channel, action, message_id, trigger_id) -> None:
        if user not in self._approvers or channel != self._channel:
            self._deny(user, action, message_id)
            return
        with self._open_store() as store:
            draft = store.get_draft(message_id)
            if draft is None:
                return
            if action == "edit":
                if draft["status"] == "pending":
                    self._slack.open_edit(trigger_id, message_id, draft["body"])
                else:
                    self._slack.tell(user, "This draft was already decided.")
                return
            status = DECISIONS.get(action)
            if status is None:
                return
            if not store.decide(message_id, status, user):
                self._slack.tell(user, "This draft was already decided.")
                return
            store.audit("decision", "ok", message_id, {"action": status, "user": user})
            if status == "approved":
                note = self._send(store, message_id, draft, user)
            else:
                note = f"{status.capitalize()} by <@{user}>. Nothing was sent."
        self._refresh(message_id, draft, note, buttons=False)
        if status == "escalated" and draft["slack_ts"]:
            self._slack.reply_in_thread(draft["slack_ts"], f"{self._mention} please review this reply draft, escalated by <@{user}>.")

    def _send(self, store, message_id: str, draft: dict, user: str) -> str:
        try:
            self._sender.reply(draft["graph_id"], draft["to_address"], draft["body"])
        except Exception as exc:
            store.settle_send(message_id, False)
            store.audit("reply_failed", "error", message_id, {"error": type(exc).__name__, "approved_by": user})
            detail = printable(exc)[:MAX_DETAIL_LENGTH] if isinstance(exc, GraphError) else ""
            log.warning("reply failed message_id=%s error=%s %s", message_id[:MAX_AUDIT_LENGTH], type(exc).__name__, detail)
            reason = f"{type(exc).__name__} {detail}".strip().replace("<", "").replace(">", "")
            return f"Approved by <@{user}>, but sending failed ({reason}). It was not retried."
        store.settle_send(message_id, True)
        store.audit("reply_sent", "ok", message_id, {"approved_by": user})
        return f"Approved by <@{user}> and sent."

    def _edit(self, user, view: dict) -> dict | None:
        message_id = view.get("private_metadata")
        if user not in self._approvers:
            self._deny(user, "edit_submit", message_id)
            return _errors("You are not allowed to edit reply drafts.")
        values = ((view.get("state") or {}).get("values") or {}).get("body") or {}
        body = ((values.get("body") or {}).get("value") or "").strip()
        if not body or len(body) > MAX_BODY_LENGTH:
            return _errors(f"The reply must have 1 to {MAX_BODY_LENGTH} characters.")
        with self._open_store() as store:
            if not store.update_body(message_id, body):
                return _errors("This draft was already decided.")
            store.audit("draft_edited", "ok", message_id, {"user": user, "length": len(body)})
            draft = store.get_draft(message_id)
        self._refresh(message_id, draft, f"Edited by <@{user}>. It still needs approval.", buttons=True)
        return None

    def _deny(self, user, action, message_id) -> None:
        details = {"user": printable(user)[:MAX_AUDIT_LENGTH], "action": printable(action)[:MAX_AUDIT_LENGTH]}
        target = message_id[:MAX_AUDIT_LENGTH] if isinstance(message_id, str) else None
        with self._open_store() as store:
            store.audit("decision_denied", "denied", target, details)
        if isinstance(user, str) and USER_ID.match(user):
            self._slack.tell(user, "You are not allowed to decide reply drafts.")

    def _refresh(self, message_id: str, draft: dict, note: str, buttons: bool) -> None:
        if draft["slack_ts"]:
            self._slack.update_draft(draft["slack_ts"], message_id, draft, note, buttons)


def listen(app_token: str, approvals: Approvals) -> SocketModeClient:
    client = SocketModeClient(app_token=app_token, web_client=WebClient())

    def on_request(client, request):
        if request.type != "interactive":
            client.send_socket_mode_response(SocketModeResponse(envelope_id=request.envelope_id))
            return
        submit = request.payload.get("type") == "view_submission"
        if not submit:
            client.send_socket_mode_response(SocketModeResponse(envelope_id=request.envelope_id))
        try:
            answer = approvals.handle(request.payload)
        except Exception as exc:
            log.error("approval failed error=%s", type(exc).__name__)
            answer = _errors("Something failed; check the gateway log.") if submit else None
        if submit:
            client.send_socket_mode_response(SocketModeResponse(envelope_id=request.envelope_id, payload=answer))

    client.socket_mode_request_listeners.append(on_request)
    client.connect()
    return client
