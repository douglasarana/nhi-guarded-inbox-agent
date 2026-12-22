from pathlib import Path

import pytest

from gateway.demo_send import DemoError, build_message

EMAILS = sorted((Path(__file__).parent.parent / "demo" / "emails").glob("*.txt"))


@pytest.mark.parametrize("path", EMAILS, ids=lambda path: path.stem)
def test_every_demo_email_builds(path):
    message = build_message(path.read_text(), "tester@gmail.com", "quotes@dialcleaning.onmicrosoft.com")

    assert message["To"] == "quotes@dialcleaning.onmicrosoft.com"
    assert message["Subject"]
    assert message["Message-ID"].startswith("<")
    assert message["Message-ID"].endswith("@gmail.com>")


def test_six_demo_emails_exist():
    assert len(EMAILS) == 6


@pytest.mark.parametrize(
    ("text", "sender"),
    [("no subject\n\nbody", "a@gmail.com"), ("Subject: x\nbody", "a@gmail.com"), ("Subject: x\n\nbody", "nobody")],
)
def test_bad_input_rejected(text, sender):
    with pytest.raises(DemoError):
        build_message(text, sender, "quotes@x")
