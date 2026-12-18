import pytest
from agentos_service_kit import ApiError

from agentos_licensing.adapters.catalog import Catalog
from agentos_licensing.adapters.cursors import Cursors
from tests.conftest import CATALOG


def test_only_modules_with_an_entitlement_are_licensable() -> None:
    catalog = Catalog.load(CATALOG)
    assert [module.id for module in catalog.modules] == ["evaluations", "finops", "governance"]
    assert catalog.entitlements == ("evaluations", "finops", "governance")
    assert catalog.name_of("finops") == "FinOps"
    assert catalog.name_of("legacy") == "legacy"


def test_shared_entitlement_is_listed_once() -> None:
    catalog = Catalog.from_document(
        {
            "modules": [
                {"id": "a", "name": "A", "kind": "optional", "entitlement": "suite",
                 "description": "x"},
                {"id": "b", "name": "B", "kind": "optional", "entitlement": "suite",
                 "description": "y"},
            ]
        }
    )  # fmt: skip
    assert catalog.entitlements == ("suite",)
    assert catalog.name_of("suite") == "A / B"


def test_cursor_round_trip_is_bound_to_its_scope() -> None:
    cursors = Cursors.from_secret("cursor-secret")
    cursor = cursors.encode("grants:tenant-a", ["2026-12-18T12:00:00+00:00", "id-1"])
    assert cursors.decode("grants:tenant-a", cursor) == ["2026-12-18T12:00:00+00:00", "id-1"]
    for scope, value in (
        ("grants:tenant-b", cursor),
        ("grants:tenant-a", cursor[:-2] + "AA"),
        ("grants:tenant-a", "not base64 !"),
    ):
        with pytest.raises(ApiError) as caught:
            cursors.decode(scope, value)
        assert (caught.value.status, caught.value.code) == (400, "bad_request")
    other = Cursors.from_secret("other-secret")
    with pytest.raises(ApiError):
        other.decode("grants:tenant-a", cursor)
