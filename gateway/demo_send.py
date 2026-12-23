import getpass
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import make_msgid

from gateway.config import load_settings

SMTP_PORT = 587
SUBJECT_PREFIX = "Subject: "


class DemoError(Exception):
    pass


def build_message(text: str, sender: str, mailbox: str) -> EmailMessage:
    first, _, rest = text.partition("\n")
    if not first.startswith(SUBJECT_PREFIX) or not rest.startswith("\n"):
        raise DemoError("demo email must start with 'Subject: ...' and a blank line")
    local, _, domain = sender.rpartition("@")
    if not local or not domain:
        raise DemoError("SMTP user must be an email address")
    message = EmailMessage()
    message["From"] = sender
    message["To"] = mailbox
    message["Subject"] = first.removeprefix(SUBJECT_PREFIX).strip()
    message["Message-ID"] = make_msgid("dial-demo", domain)
    message.set_content(rest[1:])
    return message


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m gateway.demo_send <smtp host> <smtp user> < emails (NUL-separated)", file=sys.stderr)
        return 2
    host, user = argv
    mailbox = load_settings().mailbox
    messages = [build_message(text, user, mailbox) for text in split_emails(sys.stdin.read())]
    password = getpass.getpass(f"SMTP password for {user}: ")
    with smtplib.SMTP(host, SMTP_PORT, timeout=30) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(user, password)
        for message in messages:
            smtp.send_message(message)
            print(message["Message-ID"], flush=True)
    return 0


def split_emails(text: str) -> list[str]:
    emails = [chunk for chunk in text.split("\0") if chunk.strip()]
    if not emails:
        raise DemoError("no demo email on stdin")
    return emails


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
