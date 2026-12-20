"""Authenticated credential encryption bound to the tenant and source."""

import os
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agentos_ingestion.domain.cursor import derive_key


class ConnectionSecrets:
    def __init__(self, service_secret: str) -> None:
        self._cipher = AESGCM(derive_key(service_secret, "ingestion-connections-v1"))

    def seal(self, tenant: UUID, source: UUID, token: str) -> bytes:
        nonce = os.urandom(12)
        return nonce + self._cipher.encrypt(nonce, token.encode(), tenant.bytes + source.bytes)

    def open(self, tenant: UUID, source: UUID, sealed: bytes) -> str:
        return self._cipher.decrypt(sealed[:12], sealed[12:], tenant.bytes + source.bytes).decode()
