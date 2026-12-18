"""Opaque, signed pagination cursors bound to a tenant and a listing."""

import base64
import hashlib
import hmac
import json
from typing import Any

from agentos_marketplace.application.errors import BadRequest


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Cursors:
    def __init__(self, key: bytes) -> None:
        if len(key) < 16:
            raise ValueError("cursor key must have at least 16 bytes")
        self._key = key

    def _sign(self, scope: str, body: str) -> str:
        mac = hmac.new(self._key, f"{scope}|{body}".encode(), hashlib.sha256).digest()
        return _b64(mac[:18])

    def encode(self, scope: str, position: list[Any]) -> str:
        body = _b64(json.dumps(position, separators=(",", ":")).encode())
        return f"{body}.{self._sign(scope, body)}"

    def decode(self, scope: str, cursor: str) -> list[Any]:
        body, _, signature = cursor.partition(".")
        if not body or not hmac.compare_digest(signature, self._sign(scope, body)):
            raise BadRequest("The cursor is invalid for this listing.")
        try:
            position = json.loads(_unb64(body))
        except ValueError as exc:
            raise BadRequest("The cursor is invalid for this listing.") from exc
        if not isinstance(position, list):
            raise BadRequest("The cursor is invalid for this listing.")
        return position
