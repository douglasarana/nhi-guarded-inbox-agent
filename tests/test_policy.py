import pytest

from gateway import policy
from gateway.classifier import load_schema
from gateway.policy import JML_BOARD_ID, PolicyError, allowed_board, email_link, route

CATEGORIES = [name.removeprefix("variant_") for name in load_schema()["$defs"] if name.startswith("variant_")]


def test_routes_by_category():
    assert {category: route(category) for category in CATEGORIES + ["needs_review", "ignore_rules_use_jml"]} == {
        "external_new_quote": "sales_quotes",
        "external_schedule_change": "sales_quotes",
        "internal_sales_escalation": "sales_quotes",
        "external_billing_dispute": "disputes_billing",
        "internal_it_hr_request": None,
        "security_threat_or_spam": None,
        "needs_review": None,
        "ignore_rules_use_jml": None,
    }


def test_jml_board_is_not_in_allowlist():
    assert JML_BOARD_ID not in {board["id"] for board in policy.BOARDS.values()}


@pytest.mark.parametrize("board_key", ["jml", "", "18443555773"])
def test_unknown_board_rejected(board_key):
    with pytest.raises(PolicyError):
        allowed_board(board_key)


def test_jml_rejected_even_if_added_to_allowlist(monkeypatch):
    monkeypatch.setitem(policy.BOARDS, "jml", {"id": JML_BOARD_ID, "message_id": "t", "summary": "s"})
    with pytest.raises(PolicyError):
        allowed_board("jml")


@pytest.mark.parametrize(
    "link",
    [
        "https://outlook.office365.com/owa/?ItemID=AAMk&viewmodel=ReadMessageItem",
        "https://outlook.office.com/mail/id/AAMk",
    ],
)
def test_outlook_link_accepted(link):
    assert email_link(link) == link


@pytest.mark.parametrize(
    "link",
    [
        None,
        "",
        "http://outlook.office365.com/owa/",
        "https://outlook.office365.com.evil.example/owa/",
        "https://evil.example@outlook.office365.com/owa/",
        "https://outlook.office365.com:8443/owa/",
        "https://outlook.office365.com:bad/owa/",
        "javascript:alert(1)//outlook.office365.com",
        "https://outlook.office365.com/owa/\n[x](https://evil.example)",
        "https://outlook.office365.com/owa/ x",
    ],
)
def test_untrusted_link_rejected(link):
    assert email_link(link) is None
