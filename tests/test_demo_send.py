from pathlib import Path

import pytest

from gateway.demo_send import DemoError, build_message, split_emails

EMAILS = sorted((Path(__file__).parent.parent / "demo" / "emails").glob("*.txt"))
INTERVIEW = sorted((Path(__file__).parent.parent / "demo" / "emails" / "interview").glob("*.txt"))


@pytest.mark.parametrize("path", EMAILS + INTERVIEW, ids=lambda path: path.stem)
def test_every_demo_email_builds(path):
    message = build_message(path.read_text(), "tester@gmail.com", "quotes@dialcleaning.onmicrosoft.com")

    assert message["To"] == "quotes@dialcleaning.onmicrosoft.com"
    assert message["Subject"]
    assert message["Message-ID"].startswith("<")
    assert message["Message-ID"].endswith("@gmail.com>")


def test_demo_sets_exist():
    assert len(EMAILS) == 6
    assert len(INTERVIEW) == 5


def test_split_emails_on_nul():
    assert split_emails("Subject: a\n\nx\n\0Subject: b\n\ny\n\0") == ["Subject: a\n\nx\n", "Subject: b\n\ny\n"]
    assert split_emails("Subject: a\n\nx\n") == ["Subject: a\n\nx\n"]
    with pytest.raises(DemoError):
        split_emails("\0\n")


@pytest.mark.parametrize(
    ("text", "sender"),
    [("no subject\n\nbody", "a@gmail.com"), ("Subject: x\nbody", "a@gmail.com"), ("Subject: x\n\nbody", "nobody")],
)
def test_bad_input_rejected(text, sender):
    with pytest.raises(DemoError):
        build_message(text, sender, "quotes@x")
