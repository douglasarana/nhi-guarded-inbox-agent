import hashlib
import hmac
import re
import threading
import time

MAX_SKEW_SECONDS = 300
TIMESTAMP = re.compile(r"[0-9]{1,12}")


class SignatureError(Exception):
    pass


def sign(secret: str, timestamp: str, method: str, path: str, body: bytes) -> str:
    message = b".".join([timestamp.encode(), method.encode(), path.encode(), body])
    return "sha256=" + hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


class Verifier:
    def __init__(self, secret: str, clock=time.time):
        self._secret = secret
        self._clock = clock
        self._seen = {}
        self._lock = threading.Lock()

    def verify(self, timestamp: str | None, signature: str | None, method: str, path: str, body: bytes) -> None:
        if not timestamp or not signature:
            raise SignatureError("missing signature")
        if not TIMESTAMP.fullmatch(timestamp):
            raise SignatureError("malformed timestamp")
        now = self._clock()
        if abs(now - int(timestamp)) > MAX_SKEW_SECONDS:
            raise SignatureError("timestamp outside window")
        expected = sign(self._secret, timestamp, method, path, body)
        if not hmac.compare_digest(expected.encode(), signature.encode()):
            raise SignatureError("bad signature")
        with self._lock:
            self._seen = {seen: at for seen, at in self._seen.items() if at >= now - MAX_SKEW_SECONDS}
            if signature in self._seen:
                raise SignatureError("replayed request")
            self._seen[signature] = int(timestamp)
