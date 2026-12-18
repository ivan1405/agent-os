import base64
import hashlib
import hmac
import json

from agentos_service_kit import ApiError


class Cursors:
    """Opaque, signed pagination cursors bound to a scope (for example the tenant filter)."""

    def __init__(self, key: bytes) -> None:
        self._key = key

    @classmethod
    def from_secret(cls, secret: str) -> "Cursors":
        return cls(hashlib.sha256(b"agentos-licensing:cursors:" + secret.encode()).digest())

    def _mac(self, scope: str, payload: bytes) -> bytes:
        return hmac.new(self._key, scope.encode() + b"|" + payload, hashlib.sha256).digest()[:16]

    def encode(self, scope: str, position: list[str]) -> str:
        payload = json.dumps(position, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(self._mac(scope, payload) + payload).rstrip(b"=").decode()

    def decode(self, scope: str, cursor: str) -> list[str]:
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            mac, payload = raw[:16], raw[16:]
            if not hmac.compare_digest(mac, self._mac(scope, payload)):
                raise ValueError("bad signature")
            position = json.loads(payload)
        except ValueError as exc:
            raise ApiError(400, "bad_request", "The cursor is invalid.") from exc
        if not isinstance(position, list) or not all(isinstance(item, str) for item in position):
            raise ApiError(400, "bad_request", "The cursor is invalid.")
        return position
