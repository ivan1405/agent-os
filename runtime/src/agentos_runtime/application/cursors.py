"""Opaque, signed cursors bound to tenant, filters and (for exports) a snapshot boundary."""

import base64
import hashlib
import hmac
import json
from typing import Any


class InvalidCursor(ValueError):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class CursorCodec:
    def __init__(self, secret: str) -> None:
        self._key = hashlib.sha256(f"agentos-runtime-cursor:{secret}".encode()).digest()

    def encode(self, payload: dict[str, Any]) -> str:
        body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
        return f"{body}.{self._sign(body)}"

    def decode(self, token: str, *, kind: str, binding: dict[str, Any]) -> dict[str, Any]:
        body, _, signature = token.partition(".")
        if not body or not hmac.compare_digest(signature, self._sign(body)):
            raise InvalidCursor()
        try:
            payload = json.loads(_unb64(body))
        except ValueError as exc:
            raise InvalidCursor() from exc
        if not isinstance(payload, dict) or payload.get("k") != kind:
            raise InvalidCursor()
        if any(payload.get(key) != value for key, value in binding.items()):
            raise InvalidCursor()
        return payload

    def _sign(self, body: str) -> str:
        return _b64(hmac.new(self._key, body.encode(), hashlib.sha256).digest()[:18])
