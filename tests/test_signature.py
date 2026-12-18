import pytest

from gateway.signature import SignatureError, Verifier, sign

SECRET = "test-secret"
NOW = 1_800_000_000
BODY = b"{}"


def request(timestamp=str(NOW), body=BODY):
    return timestamp, sign(SECRET, timestamp, "POST", "/v1/process", body)


def verify(verifier, timestamp, signature, body=BODY):
    verifier.verify(timestamp, signature, "POST", "/v1/process", body)


def test_valid_request_passes():
    verify(Verifier(SECRET, lambda: NOW), *request())


@pytest.mark.parametrize("timestamp, signature", [(None, None), (str(NOW), None), (None, "sha256=00"), ("", "")])
def test_missing_headers_rejected(timestamp, signature):
    with pytest.raises(SignatureError, match="missing"):
        verify(Verifier(SECRET, lambda: NOW), timestamp, signature)


@pytest.mark.parametrize("timestamp", [str(NOW - 301), str(NOW + 301)])
def test_old_or_future_timestamp_rejected(timestamp):
    with pytest.raises(SignatureError, match="window"):
        verify(Verifier(SECRET, lambda: NOW), *request(timestamp))


def test_malformed_timestamp_rejected():
    with pytest.raises(SignatureError, match="malformed"):
        verify(Verifier(SECRET, lambda: NOW), "1e9", "sha256=00")


def test_tampered_body_rejected():
    timestamp, signature = request()
    with pytest.raises(SignatureError, match="bad signature"):
        verify(Verifier(SECRET, lambda: NOW), timestamp, signature, b'{"x":1}')


def test_wrong_secret_rejected():
    timestamp = str(NOW)
    signature = sign("other-secret", timestamp, "POST", "/v1/process", BODY)
    with pytest.raises(SignatureError, match="bad signature"):
        verify(Verifier(SECRET, lambda: NOW), timestamp, signature)


def test_replay_rejected():
    verifier = Verifier(SECRET, lambda: NOW)
    verify(verifier, *request())
    with pytest.raises(SignatureError, match="replayed"):
        verify(verifier, *request())
