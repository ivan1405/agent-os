"""Opaque, signed, tenant-bound pagination cursors."""

import base64
import hashlib
import hmac
import json
from typing import Any
from uuid import UUID


class InvalidCursorError(ValueError):
    pass


class CursorCodec:
    def __init__(self, secret: str, purpose: str) -> None:
        self._key = hmac.new(secret.encode(), purpose.encode(), hashlib.sha256).digest()

    def _sign(self, body: bytes) -> str:
        return hmac.new(self._key, body, hashlib.sha256).hexdigest()[:32]

    def encode(self, tenant_id: UUID, scope: str, position: dict[str, Any]) -> str:
        body = json.dumps(
            {"t": str(tenant_id), "s": scope, "p": position}, separators=(",", ":"), sort_keys=True
        ).encode()
        return f"{base64.urlsafe_b64encode(body).decode().rstrip('=')}.{self._sign(body)}"

    def decode(self, token: str, tenant_id: UUID, scope: str) -> dict[str, Any]:
        """The cursor must have been issued by this service, for this tenant and these filters."""
        encoded, _, signature = token.partition(".")
        try:
            body = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        except ValueError as exc:
            raise InvalidCursorError("malformed cursor") from exc
        if not hmac.compare_digest(self._sign(body), signature):
            raise InvalidCursorError("cursor signature mismatch")
        payload = json.loads(body)
        if payload.get("t") != str(tenant_id) or payload.get("s") != scope:
            raise InvalidCursorError("cursor belongs to another tenant or query")
        position = payload.get("p")
        if not isinstance(position, dict):
            raise InvalidCursorError("malformed cursor")
        return position
