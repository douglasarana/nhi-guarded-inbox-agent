import logging
from collections import Counter

from gateway.classifier import NEEDS_REVIEW
from gateway.discord import DiscordError
from gateway.graph import GraphError
from gateway.monday import MondayError
from gateway.policy import PolicyError, route
from gateway.read_latest import printable

POLL_LIMIT = 10
MAX_DETAIL_LENGTH = 300
DESCRIBED_ERRORS = (MondayError, DiscordError, GraphError, PolicyError)

log = logging.getLogger("gateway.pipeline")


class Pipeline:
    def __init__(self, reader, classifier, store, monday, discord):
        self._reader = reader
        self._classifier = classifier
        self._store = store
        self._monday = monday
        self._discord = discord

    def run(self) -> dict:
        messages = self._reader.recent_messages(POLL_LIMIT, include_body=True)
        return dict(Counter(self._process(message) for message in messages))

    def _process(self, message: dict) -> str:
        message_id = message.get("internetMessageId")
        if not message_id:
            self._store.audit("message_skipped", "no_message_id")
            return "invalid"
        if not self._store.claim(message_id, message.get("receivedDateTime")):
            return "duplicate"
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
            self._discord.needs_review(message, reason)
            self._store.finish(message_id, "pending_review", category)
            self._store.audit("review_requested", "ok", message_id, {"reason": reason})
            return "pending_review"
        board_key = route(category)
        if board_key is None:
            self._store.finish(message_id, "skipped", category)
            self._store.audit("no_action", "ok", message_id, {"category": category})
            return "skipped"
        item_id = self._monday.create_task(
            board_key, message.get("subject"), message_id, result.get("summary") or "", message.get("webLink")
        )
        self._store.finish(message_id, "done", category, board_key, item_id)
        self._store.audit("task_created", "ok", message_id, {"board": board_key, "item_id": item_id})
        return "done"
