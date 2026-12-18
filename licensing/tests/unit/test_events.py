import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jsonschema
from referencing import Registry, Resource

from agentos_licensing.application.service import license_changed
from agentos_licensing.domain.models import Grant
from tests.conftest import EVENTS, TENANT_A

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
GRANT = Grant(
    id=UUID("5d6c1f0e-0000-4000-8000-000000000001"),
    tenant_id=TENANT_A,
    entitlement="finops",
    plan_id=None,
    status="active",
    valid_from=NOW,
    valid_until=NOW + timedelta(days=30),
    limits={},
    reason="Synthetic contract",
    created_at=NOW,
    updated_at=NOW,
    created_by="user:a",
    updated_by="user:a",
)


def _validate(document: dict[str, Any]) -> None:
    schema_path = EVENTS / "license.changed/v1/schema.json"
    envelope_path = EVENTS / "envelope/v1/schema.json"
    envelope = json.loads(envelope_path.read_text())
    registry: Registry[Any] = Registry().with_resource(
        envelope["$id"], Resource.from_contents(envelope)
    )
    jsonschema.Draft202012Validator(
        json.loads(schema_path.read_text()), registry=registry
    ).validate(document)


def test_event_matches_contract_and_carries_no_free_text() -> None:
    event = license_changed(GRANT, "active", "user:a1000000-0000-4000-8000-0000000000ff", NOW)
    document = event.model_dump(mode="json")
    _validate(document)
    assert event.subject == "events.license.changed.v1"
    assert (document["producer"], document["tenant_id"]) == ("licensing", str(TENANT_A))
    assert document["data"] == {
        "grant_id": "5d6c1f0e-0000-4000-8000-000000000001",
        "entitlement": "finops",
        "status": "active",
        "valid_from": "2026-12-18T12:00:00+00:00",
        "valid_until": "2027-01-17T12:00:00+00:00",
        "changed_by": "user:a1000000-0000-4000-8000-0000000000ff",
    }
    assert "Synthetic contract" not in json.dumps(document)


def test_open_ended_grant_event_is_valid() -> None:
    event = license_changed(
        replace(GRANT, valid_from=None, valid_until=None), "revoked", "system:licensing", NOW
    )
    _validate(event.model_dump(mode="json"))
    assert (event.data["valid_from"], event.data["valid_until"]) == (None, None)
