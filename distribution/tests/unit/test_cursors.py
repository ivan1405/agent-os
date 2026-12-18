from datetime import UTC, datetime
from uuid import UUID

import pytest

from agentos_distribution.application.cursors import CursorCodec
from agentos_distribution.application.errors import DistributionError

TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
OTHER_TENANT = UUID("9e8d7c6b-5a49-4382-a1b0-c9d8e7f6a5b4")
AT = datetime(2026, 12, 18, 10, 30, tzinfo=UTC)
ITEM = UUID("5f0c9a52-6f0e-4c1e-9d8a-2a7f4b1c0001")
codec = CursorCodec("synthetic-service-secret")


def rejected(cursor: str, tenant: UUID = TENANT, listing: str = "channels:*") -> tuple[int, str]:
    with pytest.raises(DistributionError) as caught:
        codec.decode(cursor, tenant, listing)
    return caught.value.status, caught.value.reason


def test_round_trip() -> None:
    cursor = codec.encode(TENANT, "channels:*", AT, ITEM)
    assert codec.decode(cursor, TENANT, "channels:*") == (AT, ITEM)


def test_cursor_is_bound_to_its_tenant() -> None:
    cursor = codec.encode(TENANT, "channels:*", AT, ITEM)
    assert rejected(cursor, tenant=OTHER_TENANT) == (400, "invalid_cursor")


def test_cursor_is_bound_to_its_listing() -> None:
    cursor = codec.encode(TENANT, "channels:*", AT, ITEM)
    assert rejected(cursor, listing="credentials") == (400, "invalid_cursor")


def test_tampered_cursor_is_rejected() -> None:
    body, signature = codec.encode(TENANT, "channels:*", AT, ITEM).split(".")
    forged = CursorCodec("another-secret").encode(OTHER_TENANT, "channels:*", AT, ITEM)
    assert rejected(f"{forged.split('.')[0]}.{signature}") == (400, "invalid_cursor")
    assert rejected(f"{body}.{forged.split('.')[1]}") == (400, "invalid_cursor")


@pytest.mark.parametrize("cursor", ["", "not-a-cursor", "a.b", "%%%.%%%"])
def test_garbage_is_rejected(cursor: str) -> None:
    assert rejected(cursor) == (400, "invalid_cursor")
