from gateway.monday import MondayError
from gateway.pipeline import POLL_LIMIT, STUCK_MINUTES, Pipeline


class FakeReader:
    def __init__(self, messages):
        self.messages = messages
        self.calls = []

    def recent_messages(self, limit, include_body=False):
        self.calls.append((limit, include_body))
        return self.messages


class FakeClassifier:
    def __init__(self, results):
        self.results = results

    def classify(self, message):
        return self.results[message["internetMessageId"]]


class FakeStore:
    def __init__(self, processed=(), stuck=()):
        self.processed = set(processed)
        self.stuck_ids = list(stuck)
        self.finished = {}
        self.audits = []
        self.drafts = {}

    def stuck(self, minutes):
        assert minutes == STUCK_MINUTES
        return self.stuck_ids

    def claim(self, message_id, received_at):
        if message_id in self.processed:
            return False
        self.processed.add(message_id)
        return True

    def finish(self, message_id, status, category=None, board_key=None, monday_item_id=None):
        self.finished[message_id] = (status, category, board_key, monday_item_id)

    def audit(self, event, outcome, message_id=None, details=None):
        self.audits.append((event, outcome, message_id))

    def save_draft(self, message_id, graph_id, to_address, subject, body):
        self.drafts[message_id] = (graph_id, to_address, subject, body)

    def set_slack_ts(self, message_id, ts):
        self.drafts[message_id] += (ts,)


class FakeMonday:
    def __init__(self, fail=None, items=None):
        self.fail = fail
        self.items = items or {}
        self.tasks = []

    def find_item(self, message_id):
        if isinstance(self.items.get(message_id), Exception):
            raise self.items[message_id]
        return self.items.get(message_id)

    def create_task(self, board_key, message, result):
        if self.fail:
            raise self.fail
        self.tasks.append((board_key, message["internetMessageId"]))
        return "item-1"


class FakeSlack:
    def __init__(self):
        self.cards = []
        self.drafts = []

    def draft_card(self, message_id, draft, web_link=None):
        self.drafts.append(message_id)
        return "171.001"

    def needs_review(self, message, reason):
        self.cards.append((message["internetMessageId"], reason))


class FakeDrafter:
    def __init__(self, outcome="Thanks, DIAL Cleaning team"):
        self.outcome = outcome
        self.calls = []

    def draft(self, message, result):
        self.calls.append(message["internetMessageId"])
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def message(message_id):
    return {
        "id": f"graph-{message_id}",
        "internetMessageId": message_id,
        "subject": "s",
        "from": {"emailAddress": {"address": "ana@acme.example"}},
        "receivedDateTime": "2026-12-18T10:00:00Z",
    }


def result(category, injection=False):
    return {"category": category, "confidence": 0.9, "summary": "x", "injection_suspected": injection}


def run(messages, results, store=None, monday=None, drafter=None):
    store = store or FakeStore()
    monday = monday or FakeMonday()
    slack = FakeSlack()
    reader = FakeReader(messages)
    counts = Pipeline(reader, FakeClassifier(results), store, monday, slack, drafter or FakeDrafter(), "Quotes@dial.example").run()
    return counts, store, monday, slack, reader


def test_routes_each_message_to_its_action():
    messages = [message(m) for m in ("<q>", "<d>", "<r>", "<hr>")]
    results = {
        "<q>": result("external_new_quote"),
        "<d>": result("external_billing_dispute"),
        "<r>": {"category": "needs_review", "confidence": 0.0},
        "<hr>": result("internal_it_hr_request"),
    }
    counts, store, monday, slack, reader = run(messages, results)

    assert reader.calls == [(POLL_LIMIT, True)]
    assert counts == {"done": 2, "pending_review": 1, "skipped": 1}
    assert monday.tasks == [("sales_quotes", "<q>"), ("disputes_billing", "<d>")]
    assert slack.cards == [("<r>", "classifier output failed validation")]
    assert store.finished["<q>"] == ("done", "external_new_quote", "sales_quotes", "item-1")
    assert store.finished["<hr>"][0] == "skipped"


def test_already_processed_message_does_nothing():
    counts, store, monday, slack, _ = run([message("<q>")], {}, store=FakeStore(processed={"<q>"}))
    assert counts == {"duplicate": 1}
    assert monday.tasks == slack.cards == store.audits == []


def test_suspected_injection_goes_to_review_not_monday():
    counts, _, monday, slack, _ = run([message("<q>")], {"<q>": result("external_new_quote", injection=True)})
    assert counts == {"pending_review": 1}
    assert monday.tasks == []
    assert slack.cards == [("<q>", "possible prompt injection")]


def test_failure_is_recorded_and_next_message_still_runs():
    messages = [message("<a>"), message("<b>")]
    results = {"<a>": result("external_new_quote"), "<b>": {"category": "needs_review", "confidence": 0.0}}
    counts, store, _, slack, _ = run(messages, results, monday=FakeMonday(fail=RuntimeError("email body text")))
    assert counts == {"failed": 1, "pending_review": 1}
    assert store.finished["<a>"][0] == "failed"
    assert ("processing_failed", "error", "<a>") in store.audits
    assert slack.cards == [("<b>", "classifier output failed validation")]


def test_message_without_id_is_skipped_without_claim():
    counts, store, _, _, _ = run([{"subject": "no id"}], {})
    assert counts == {"invalid": 1}
    assert store.processed == set()
    assert store.audits == [("message_skipped", "no_message_id", None)]


def test_log_describes_gateway_errors_but_not_others(caplog):
    run([message("<a>")], {"<a>": result("external_new_quote")}, monday=FakeMonday(fail=MondayError("HTTP 401")))
    run([message("<b>")], {"<b>": result("external_new_quote")}, monday=FakeMonday(fail=RuntimeError("email body text")))
    assert "MondayError HTTP 401" in caplog.text
    assert "email body text" not in caplog.text


def test_sweep_settles_stuck_messages_before_reading_mail():
    store = FakeStore(processed={"<found>", "<lost>", "<down>"}, stuck=["<found>", "<lost>", "<down>"])
    monday = FakeMonday(items={"<found>": ("sales_quotes", "item-9"), "<down>": MondayError("HTTP 500")})
    counts, store, _, _, _ = run([], {}, store=store, monday=monday)

    assert counts == {"recovered": 1, "released": 1, "stuck": 1}
    assert store.finished == {
        "<found>": ("done", None, "sales_quotes", "item-9"),
        "<lost>": ("failed", None, None, None),
    }
    assert ("sweep_failed", "error", "<down>") in store.audits


def test_drafts_only_external_categories_without_injection():
    messages = [message(m) for m in ("<q>", "<esc>", "<inj>", "<r>")]
    results = {
        "<q>": result("external_new_quote"),
        "<esc>": result("internal_sales_escalation"),
        "<inj>": result("external_new_quote", injection=True),
        "<r>": {"category": "needs_review", "confidence": 0.0},
    }
    drafter = FakeDrafter()
    _, store, _, slack, _ = run(messages, results, drafter=drafter)
    assert drafter.calls == ["<q>"]
    assert ("draft_created", "ok", "<q>") in store.audits
    assert store.drafts == {"<q>": ("graph-<q>", "ana@acme.example", "s", "Thanks, DIAL Cleaning team", "171.001")}
    assert slack.drafts == ["<q>"]


def test_no_draft_without_graph_id_or_sender():
    drafter = FakeDrafter()
    bare = {"internetMessageId": "<q>", "subject": "s"}
    counts, store, _, _, _ = run([bare], {"<q>": result("external_new_quote")}, drafter=drafter)
    assert counts == {"done": 1}
    assert drafter.calls == []
    assert ("draft_failed", "no_recipient", "<q>") in store.audits


def test_draft_failure_keeps_message_done():
    for outcome, audit in ((RuntimeError("email body text"), ("draft_failed", "error", "<q>")), (None, ("draft_failed", "invalid", "<q>"))):
        counts, store, monday, _, _ = run([message("<q>")], {"<q>": result("external_new_quote")}, drafter=FakeDrafter(outcome))
        assert counts == {"done": 1}
        assert store.finished["<q>"][0] == "done"
        assert monday.tasks == [("sales_quotes", "<q>")]
        assert audit in store.audits


def test_own_replies_are_skipped_without_classifying():
    own = {**message("<own>"), "from": {"emailAddress": {"address": "quotes@DIAL.example"}}}
    counts, store, monday, slack, _ = run([own], {})
    assert counts == {"skipped": 1}
    assert store.finished["<own>"][0] == "skipped"
    assert ("own_message_skipped", "ok", "<own>") in store.audits
    assert monday.tasks == slack.drafts == []
