from uuid import UUID

import pytest

from agentos_ingestion.domain.cursor import CursorCodec, InvalidCursorError, derive_key

TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
OTHER = UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")
codec = CursorCodec(derive_key("service-secret-for-tests", "ingestion-cursor-v1"))


def test_cursor_round_trips_for_same_tenant_and_listing() -> None:
    cursor = codec.encode("usage", TENANT, {"a": 5, "b": 9})
    assert codec.decode(cursor, "usage", TENANT) == {"a": 5, "b": 9}


def test_cursor_is_rejected_for_another_tenant_listing_or_key() -> None:
    cursor = codec.encode("usage", TENANT, {"a": 5, "b": 9})
    with pytest.raises(InvalidCursorError):
        codec.decode(cursor, "usage", OTHER)
    with pytest.raises(InvalidCursorError):
        codec.decode(cursor, "sources", TENANT)
    other_key = CursorCodec(derive_key("another-secret", "ingestion-cursor-v1"))
    with pytest.raises(InvalidCursorError):
        other_key.decode(cursor, "usage", TENANT)


def test_tampered_or_garbage_cursor_is_rejected() -> None:
    body, signature = codec.encode("usage", TENANT, {"a": 5, "b": 9}).split(".")
    forged = CursorCodec(derive_key("x" * 40, "p")).encode("usage", TENANT, {"a": 0, "b": 99})
    with pytest.raises(InvalidCursorError):
        codec.decode(f"{forged.split('.')[0]}.{signature}", "usage", TENANT)
    for garbage in ("", "abc", "a.b.c", f"{body}."):
        with pytest.raises(InvalidCursorError):
            codec.decode(garbage, "usage", TENANT)


def test_short_keys_are_refused() -> None:
    with pytest.raises(ValueError, match="32 bytes"):
        CursorCodec(b"short")
