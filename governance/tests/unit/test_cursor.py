from uuid import UUID

import pytest
from agentos_service_kit import ApiError

from agentos_governance.adapters.cursor import CursorCodec

TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
OTHER = UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")


def test_round_trip() -> None:
    codec = CursorCodec(b"k" * 32)
    cursor = codec.encode(TENANT, "approvals", ["2026-12-18T12:00:00+00:00", "abc"])
    assert codec.decode(cursor, TENANT, "approvals") == ["2026-12-18T12:00:00+00:00", "abc"]


@pytest.mark.parametrize(
    ("tenant", "listing", "key"),
    [
        (OTHER, "approvals", b"k" * 32),
        (TENANT, "policies", b"k" * 32),
        (TENANT, "approvals", b"x" * 32),
    ],
)
def test_cursor_is_bound_to_tenant_listing_and_key(tenant: UUID, listing: str, key: bytes) -> None:
    cursor = CursorCodec(b"k" * 32).encode(TENANT, "approvals", ["a", "b"])
    with pytest.raises(ApiError) as caught:
        CursorCodec(key).decode(cursor, tenant, listing)
    assert (caught.value.status, caught.value.code) == (400, "bad_request")


@pytest.mark.parametrize("cursor", ["", "not-a-cursor", "e30.AAAA", "!!!.???"])
def test_garbage_is_rejected(cursor: str) -> None:
    with pytest.raises(ApiError) as caught:
        CursorCodec(b"k" * 32).decode(cursor, TENANT, "approvals")
    assert caught.value.code == "bad_request"
