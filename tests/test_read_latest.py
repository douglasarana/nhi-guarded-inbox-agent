from gateway.read_latest import format_message


def test_format_message():
    message = {
        "subject": "Quote\x1b[31m request\r\n",
        "from": {"emailAddress": {"name": "Ana", "address": "ana@example.com"}},
        "receivedDateTime": "2026-12-12T10:00:00Z",
    }
    assert format_message(message) == (
        "Subject: Quote [31m request  \n"
        "From: Ana <ana@example.com>\n"
        "Received: 2026-12-12T10:00:00Z"
    )


def test_format_message_missing_fields():
    assert format_message({}) == "Subject: \nFrom:  <>\nReceived: "
