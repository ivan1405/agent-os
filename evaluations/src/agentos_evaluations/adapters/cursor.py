import base64
import binascii
import hashlib
import hmac
import json
from collections.abc import Sequence
from uuid import UUID

from agentos_evaluations.application.errors import BadRequestError


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class CursorCodec:
    """Opaque keyset cursors signed with HMAC and bound to one tenant and one listing."""

    def __init__(self, key: bytes) -> None:
        self._key = key

    def _sign(self, payload: bytes) -> bytes:
        return hmac.new(self._key, payload, hashlib.sha256).digest()[:16]

    def encode(self, tenant_id: UUID, listing: str, values: Sequence[str]) -> str:
        payload = json.dumps(
            {"t": str(tenant_id), "l": listing, "v": list(values)}, separators=(",", ":")
        ).encode()
        return f"{_b64(payload)}.{_b64(self._sign(payload))}"

    def decode(self, cursor: str, tenant_id: UUID, listing: str) -> list[str]:
        try:
            body, signature = cursor.split(".", 1)
            payload = _unb64(body)
            valid = hmac.compare_digest(self._sign(payload), _unb64(signature))
            data = json.loads(payload) if valid else None
        except (ValueError, binascii.Error):
            data = None
        if (
            not isinstance(data, dict)
            or data.get("t") != str(tenant_id)
            or data.get("l") != listing
            or not isinstance(data.get("v"), list)
        ):
            raise BadRequestError("The cursor is invalid.")
        return [str(value) for value in data["v"]]
