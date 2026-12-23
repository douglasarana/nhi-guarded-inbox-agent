import logging
from collections import Counter

from gateway.classifier import NEEDS_REVIEW
from gateway.drafter import DRAFT_CATEGORIES
from gateway.graph import GraphError
from gateway.monday import MondayError
from gateway.policy import PolicyError, route
from gateway.read_latest import printable
from gateway.slack import SlackError

POLL_LIMIT = 10
STUCK_MINUTES = 15
MAX_DETAIL_LENGTH = 300
DESCRIBED_ERRORS = (MondayError, SlackError, GraphError, PolicyError)

log = logging.getLogger("gateway.pipeline")


class Pipeline:
    def __init__(self, reader, classifier, store, monday, slack, drafter, mailbox: str):
        self._reader = reader
        self._classifier = classifier
        self._store = store
        self._monday = monday
        self._slack = slack
        self._drafter = drafter
        self._mailbox = mailbox.lower()

    def run(self) -> dict:
        counts = Counter(self._sweep(message_id) for message_id in self._store.stuck(STUCK_MINUTES))
        messages = self._reader.recent_messages(POLL_LIMIT, include_body=True)
        counts.update(self._process(message) for message in messages)
        return dict(counts)

    def _sweep(self, message_id: str) -> str:
        try:
            found = self._monday.find_item(message_id)
        except Exception as exc:
            self._store.audit("sweep_failed", "error", message_id, {"error": type(exc).__name__})
            log.warning("sweep failed message_id=%s error=%s", message_id[:200], type(exc).__name__)
            return "stuck"
        if found:
            board_key, item_id = found
            self._store.finish(message_id, "done", None, board_key, item_id)
            self._store.audit("sweep_recovered", "ok", message_id, {"board": board_key, "item_id": item_id})
            return "recovered"
        self._store.finish(message_id, "failed")
        self._store.audit("sweep_released", "ok", message_id)
        return "released"

    def _process(self, message: dict) -> str:
        message_id = message.get("internetMessageId")
        if not message_id:
            self._store.audit("message_skipped", "no_message_id")
            return "invalid"
        if not self._store.claim(message_id, message.get("receivedDateTime")):
            return "duplicate"
        sender = ((message.get("from") or {}).get("emailAddress") or {}).get("address")
        if isinstance(sender, str) and sender.lower() == self._mailbox:
            self._store.finish(message_id, "skipped")
            self._store.audit("own_message_skipped", "ok", message_id)
            return "skipped"
        try:
            return self._handle(message_id, message)
        except Exception as exc:
            self._store.finish(message_id, "failed")
            self._store.audit("processing_failed", "error", message_id, {"error": type(exc).__name__})
            detail = printable(exc)[:MAX_DETAIL_LENGTH] if isinstance(exc, DESCRIBED_ERRORS) else ""
            log.warning("processing failed message_id=%s error=%s %s", message_id[:200], type(exc).__name__, detail)
            return "failed"

    def _handle(self, message_id: str, message: dict) -> str:
        result = self._classifier.classify(message)
        category = result["category"]
        injection = bool(result.get("injection_suspected"))
        self._store.audit(
            "classified",
            "ok",
            message_id,
            {"category": category, "confidence": result.get("confidence"), "injection_suspected": injection},
        )
        if category == NEEDS_REVIEW or injection:
            reason = "possible prompt injection" if injection else "classifier output failed validation"
            self._slack.needs_review(message, reason)
            self._store.finish(message_id, "pending_review", category)
            self._store.audit("review_requested", "ok", message_id, {"reason": reason})
            return "pending_review"
        board_key = route(category)
        if board_key is None:
            self._store.finish(message_id, "skipped", category)
            self._store.audit("no_action", "ok", message_id, {"category": category})
            return "skipped"
        item_id = self._monday.create_task(board_key, message, result)
        self._store.finish(message_id, "done", category, board_key, item_id)
        self._store.audit("task_created", "ok", message_id, {"board": board_key, "item_id": item_id})
        if category in DRAFT_CATEGORIES:
            self._draft(message_id, message, result)
        return "done"

    def _draft(self, message_id: str, message: dict, result: dict) -> None:
        to_address = ((message.get("from") or {}).get("emailAddress") or {}).get("address")
        if not message.get("id") or not to_address:
            self._store.audit("draft_failed", "no_recipient", message_id)
            return
        try:
            body = self._drafter.draft(message, result)
            if body is not None:
                draft = {"to_address": to_address, "subject": printable(message.get("subject")), "body": body}
                self._store.save_draft(message_id, message["id"], **draft)
                self._store.set_slack_ts(message_id, self._slack.draft_card(message_id, draft, message.get("webLink")))
        except Exception as exc:
            self._store.audit("draft_failed", "error", message_id, {"error": type(exc).__name__})
            log.warning("draft failed message_id=%s error=%s", message_id[:200], type(exc).__name__)
            return
        if body is None:
            self._store.audit("draft_failed", "invalid", message_id)
            return
        self._store.audit("draft_created", "ok", message_id, {"length": len(body)})
