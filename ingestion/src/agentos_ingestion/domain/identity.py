"""Stable, tenant-scoped identifiers. Hashes keep raw paths and provider text out of keys."""

import hashlib
import re
from uuid import UUID, uuid5

_EVENT_NAMESPACE = UUID("5d7b3f0e-7c55-4c0b-9a59-0f6b8a1c2d10")
_ALIAS = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,59}$")


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def usage_id(tenant_id: UUID, kind: str, scope: str, identity: str) -> str:
    """Same tenant, tool and call identity always yield the same id (reimport, overlap, replay)."""
    return "ing_" + _digest("usage", str(tenant_id), kind, scope, identity)[:40]


def record_hash(kind: str, record_key: str) -> str:
    return _digest("record", kind, record_key)[:40]


def project_key(tenant_id: UUID, kind: str, project: str) -> str:
    return "prj_" + _digest("project", str(tenant_id), kind, project)[:20]


def default_project_label(key: str) -> str:
    """Redacted display label. Owners replace it with an alias; it never contains the path."""
    return f"project {key[4:12]}"


def file_id(source_id: UUID, relative_path: str) -> str:
    return "fil_" + _digest("file", str(source_id), relative_path)[:20]


def line_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]


def usage_event_id(tenant_id: UUID, usage: str) -> UUID:
    return uuid5(_EVENT_NAMESPACE, f"usage:{tenant_id}:{usage}")


def session_event_id(tenant_id: UUID, session_pk: UUID, revision: int) -> UUID:
    return uuid5(_EVENT_NAMESPACE, f"session:{tenant_id}:{session_pk}:{revision}")


def valid_alias(alias: str) -> bool:
    return bool(_ALIAS.match(alias))
