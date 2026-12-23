from contextlib import contextmanager

import pytest

from gateway.approvals import Approvals
from gateway.config import ConfigError
from gateway.graph import GraphError

CHANNEL = "C0D02E0HCEL"
APPROVER = "U0APPROVER"
MID = "<q@x>"


class FakeStore:
    def __init__(self, status="pending"):
        self.draft = {
            "graph_id": "AAMk1",
            "to_address": "ana@acme.example",
            "subject": "Quote",
            "body": "Draft text",
            "status": status,
            "slack_ts": "171.001",
            "decided_by": None,
        }
        self.audits = []

    def get_draft(self, message_id):
        return dict(self.draft) if message_id == MID else None

    def decide(self, message_id, status, user):
        if self.draft["status"] != "pending":
            return False
        self.draft.update(status=status, decided_by=user)
        return True

    def update_body(self, message_id, body):
        if self.draft["status"] != "pending":
            return False
        self.draft["body"] = body
        return True

    def settle_send(self, message_id, sent):
        assert self.draft["status"] == "approved"
        self.draft["status"] = "sent" if sent else "send_failed"

    def audit(self, event, outcome, message_id=None, details=None):
        self.audits.append((event, outcome, details))


class FakeSlack:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *args: self.calls.append((name, *args))


class FakeSender:
    def __init__(self, fail=None):
        self.fail = fail
        self.sent = []

    def reply(self, graph_id, to_address, body):
        if self.fail:
            raise self.fail
        self.sent.append((graph_id, to_address, body))


def make(status="pending", sender=None, escalate_to="S0SALESLEAD"):
    store, slack, sender = FakeStore(status), FakeSlack(), sender or FakeSender()

    @contextmanager
    def open_store():
        yield store

    return Approvals(open_store, slack, sender, [APPROVER], CHANNEL, escalate_to), store, slack, sender


def click(action, user=APPROVER, channel=CHANNEL):
    return {
        "type": "block_actions",
        "user": {"id": user},
        "channel": {"id": channel},
        "trigger_id": "trig",
        "actions": [{"action_id": action, "value": MID}],
    }


def submit(body, user=APPROVER):
    return {
        "type": "view_submission",
        "user": {"id": user},
        "view": {"callback_id": "edit_draft", "private_metadata": MID, "state": {"values": {"body": {"body": {"value": body}}}}},
    }


def test_approve_sends_once_even_if_clicked_twice():
    approvals, store, slack, sender = make()
    approvals.handle(click("approve"))
    approvals.handle(click("approve"))
    assert sender.sent == [("AAMk1", "ana@acme.example", "Draft text")]
    assert store.draft["status"] == "sent"
    assert [a[0] for a in store.audits] == ["decision", "reply_sent"]
    assert ("tell", APPROVER, "This draft was already decided.") in slack.calls


def test_non_approver_and_foreign_channel_are_denied():
    approvals, store, slack, sender = make()
    approvals.handle(click("approve", user="U0STRANGER"))
    approvals.handle(click("approve", channel="C0OTHER"))
    assert sender.sent == []
    assert store.draft["status"] == "pending"
    assert [a[:2] for a in store.audits] == [("decision_denied", "denied")] * 2


def test_send_failure_is_recorded_and_not_retried():
    approvals, store, slack, _ = make(sender=FakeSender(fail=RuntimeError("graph down")))
    approvals.handle(click("approve"))
    assert store.draft["status"] == "send_failed"
    assert store.audits[-1] == ("reply_failed", "error", {"error": "RuntimeError", "approved_by": APPROVER})
    update = [c for c in slack.calls if c[0] == "update_draft"][0]
    assert "sending failed" in update[4] and update[5] is False


def test_reject_and_escalate_send_nothing():
    approvals, store, slack, sender = make()
    approvals.handle(click("escalate"))
    assert store.draft["status"] == "escalated"
    assert sender.sent == []
    assert ("reply_in_thread", "171.001", "<!subteam^S0SALESLEAD> please review this reply draft, escalated by <@U0APPROVER>.") in slack.calls
    approvals.handle(click("reject"))
    assert store.draft["status"] == "escalated"


def test_edit_saves_body_and_keeps_buttons():
    approvals, store, slack, sender = make()
    approvals.handle(click("edit"))
    assert ("open_edit", "trig", MID, "Draft text") in slack.calls
    assert approvals.handle(submit("  New text  ")) is None
    assert store.draft["body"] == "New text"
    assert sender.sent == []
    assert slack.calls[-1][0] == "update_draft" and slack.calls[-1][5] is True


def test_edit_rejected_when_decided_empty_or_not_approver():
    approvals, store, _, _ = make(status="sent")
    assert approvals.handle(submit("New text"))["errors"]["body"] == "This draft was already decided."
    approvals, store, _, _ = make()
    assert "1 to 2000" in approvals.handle(submit("   "))["errors"]["body"]
    assert "not allowed" in approvals.handle(submit("x", user="U0STRANGER"))["errors"]["body"]
    assert store.draft["body"] == "Draft text"


@pytest.mark.parametrize("approvers, escalate_to", [([], "U0LEAD"), (["not-an-id"], "U0LEAD"), (["U0A"], "")])
def test_bad_approval_config_refuses_to_start(approvers, escalate_to):
    with pytest.raises(ConfigError):
        Approvals(None, None, None, approvers, CHANNEL, escalate_to)


def test_graph_error_code_is_shown_on_the_card():
    approvals, _, slack, _ = make(sender=FakeSender(fail=GraphError("403 ErrorAccessDenied: <b>Access is denied</b>")))
    approvals.handle(click("approve"))
    note = [c for c in slack.calls if c[0] == "update_draft"][0][4]
    assert "GraphError 403 ErrorAccessDenied: bAccess is denied/b" in note
