"""Opaque pagination cursors, signed and bound to the tenant and the listing they came from."""

import base64
import binascii
import hashlib
import hmac
import json
from datetime import datetime
from uuid import UUID

from agentos_distribution.application.errors import DistributionError


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _invalid() -> DistributionError:
    return DistributionError(400, "bad_request", "invalid_cursor", "The cursor is invalid.")


class CursorCodec:
    def __init__(self, secret: str) -> None:
        self._key = hashlib.sha256(b"agentos-distribution-cursor\x00" + secret.encode()).digest()

    def encode(self, tenant_id: UUID, listing: str, at: datetime, item_id: UUID) -> str:
        body = json.dumps(
            {"t": str(tenant_id), "l": listing, "a": at.isoformat(), "i": str(item_id)},
            separators=(",", ":"),
        ).encode()
        return f"{_encode(body)}.{_encode(self._sign(body))}"

    def decode(self, cursor: str, tenant_id: UUID, listing: str) -> tuple[datetime, UUID]:
        try:
            body_text, signature_text = cursor.split(".", 1)
            body, signature = _decode(body_text), _decode(signature_text)
        except (ValueError, binascii.Error) as exc:
            raise _invalid() from exc
        if not hmac.compare_digest(signature, self._sign(body)):
            raise _invalid()
        try:
            data = json.loads(body)
            if data["t"] != str(tenant_id) or data["l"] != listing:
                raise _invalid()
            return datetime.fromisoformat(data["a"]), UUID(data["i"])
        except (KeyError, TypeError, ValueError) as exc:
            raise _invalid() from exc

    def _sign(self, body: bytes) -> bytes:
        return hmac.new(self._key, body, hashlib.sha256).digest()[:18]
