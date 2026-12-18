"""Local MCP test credentials: random bearer tokens shown once and stored only as SHA-256 hashes.

They are a development and evaluation mechanism, separate from any production authorization
integration (OAuth for ChatGPT, Claude or Copilot Studio is out of scope for this release).
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

TOKEN_PREFIX = "aosmcp_"  # noqa: S105 - public token prefix, not a secret
_TOKEN = re.compile(r"^aosmcp_[A-Za-z0-9_-]{43}$")
DISPLAY_PREFIX_LENGTH = len(TOKEN_PREFIX) + 6


class CredentialKind(StrEnum):
    LOCAL_TEST = "local_test"
    PROBE = "probe"


@dataclass(frozen=True, slots=True)
class IssuedToken:
    token: str
    display_prefix: str
    token_hash: str


def issue_token() -> IssuedToken:
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    return IssuedToken(token, token[:DISPLAY_PREFIX_LENGTH], hash_token(token))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", errors="replace")).hexdigest()


def is_local_token(token: str) -> bool:
    return token.startswith(TOKEN_PREFIX)


def is_well_formed(token: str) -> bool:
    return _TOKEN.fullmatch(token) is not None


@dataclass(frozen=True, slots=True)
class Credential:
    id: UUID
    tenant_id: UUID
    name: str
    kind: CredentialKind
    display_prefix: str
    channel_id: UUID | None
    created_by: UUID | None
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    last_used_at: datetime | None

    def denial(self, now: datetime) -> str | None:
        """None when usable, otherwise the reason code."""
        if self.revoked_at is not None:
            return "credential_revoked"
        if now >= self.expires_at:
            return "credential_expired"
        return None
