"""Opaque pagination cursors: HMAC-signed, bound to tenant, listing and filters."""

import base64
import hashlib
import hmac
import json
from typing import Any
from uuid import UUID


class InvalidCursorError(ValueError):
    pass


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class CursorCodec:
    def __init__(self, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("cursor key must be at least 32 bytes")
        self._key = key

    def _sign(self, body: bytes) -> str:
        return _b64(hmac.new(self._key, body, hashlib.sha256).digest())

    def encode(self, listing: str, tenant_id: UUID, position: dict[str, Any]) -> str:
        body = json.dumps(
            {"v": 1, "l": listing, "t": str(tenant_id), "p": position},
            separators=(",", ":"),
            sort_keys=True,
        ).encode()
        return f"{_b64(body)}.{self._sign(body)}"

    def decode(self, cursor: str, listing: str, tenant_id: UUID) -> dict[str, Any]:
        try:
            body_text, signature = cursor.split(".", 1)
            body = _unb64(body_text)
        except (ValueError, TypeError) as exc:
            raise InvalidCursorError("malformed cursor") from exc
        if not hmac.compare_digest(signature, self._sign(body)):
            raise InvalidCursorError("cursor signature mismatch")
        try:
            data = json.loads(body)
        except json.JSONDecodeError as exc:
            raise InvalidCursorError("malformed cursor") from exc
        if not isinstance(data, dict) or data.get("v") != 1 or data.get("l") != listing:
            raise InvalidCursorError("cursor is for another listing")
        if data.get("t") != str(tenant_id):
            raise InvalidCursorError("cursor is for another tenant")
        position = data.get("p")
        if not isinstance(position, dict):
            raise InvalidCursorError("malformed cursor")
        return position


def derive_key(service_secret: str, purpose: str) -> bytes:
    return hmac.new(service_secret.encode(), purpose.encode(), hashlib.sha256).digest()
