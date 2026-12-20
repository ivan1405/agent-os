"""Authenticated credential encryption bound to the tenant and source."""

import base64
import json
import os
import secrets
import time
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agentos_ingestion.domain.cursor import derive_key

STATE_SECONDS = 600


class InvalidState(ValueError):
    pass


class ConnectionSecrets:
    def __init__(self, service_secret: str) -> None:
        self._cipher = AESGCM(derive_key(service_secret, "ingestion-connections-v1"))
        self._states = AESGCM(derive_key(service_secret, "ingestion-oauth-state-v1"))

    def seal(self, tenant: UUID, source: UUID, token: str) -> bytes:
        nonce = os.urandom(12)
        return nonce + self._cipher.encrypt(nonce, token.encode(), tenant.bytes + source.bytes)

    def open(self, tenant: UUID, source: UUID, sealed: bytes) -> str:
        return self._cipher.decrypt(sealed[:12], sealed[12:], tenant.bytes + source.bytes).decode()

    def issue_state(self, tenant: UUID, subject: str, kind: str) -> tuple[str, str]:
        """An OAuth `state` bound to the tenant and user, carrying the encrypted PKCE verifier."""
        verifier = secrets.token_urlsafe(64)
        payload = json.dumps({"k": kind, "v": verifier, "e": int(time.time()) + STATE_SECONDS})
        nonce = os.urandom(12)
        sealed = nonce + self._states.encrypt(
            nonce, payload.encode(), tenant.bytes + subject.encode()
        )
        return base64.urlsafe_b64encode(sealed).rstrip(b"=").decode(), verifier

    def open_state(self, tenant: UUID, subject: str, state: str) -> tuple[str, str]:
        """The provider kind and PKCE verifier, if `state` was issued to this user and tenant."""
        try:
            sealed = base64.urlsafe_b64decode(state + "=" * (-len(state) % 4))
            payload = json.loads(
                self._states.decrypt(sealed[:12], sealed[12:], tenant.bytes + subject.encode())
            )
        except (ValueError, InvalidTag) as exc:
            raise InvalidState from exc
        if not isinstance(payload, dict) or int(payload.get("e", 0)) < time.time():
            raise InvalidState
        return str(payload["k"]), str(payload["v"])
