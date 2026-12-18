import json
from datetime import datetime
from pathlib import Path
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from referencing import Registry, Resource

from agentos_messaging import EventEnvelope, broker_permissions, durable_name, parse_event_ref

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts" / "events"
TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")


def test_new_envelope_derives_type_version_and_subject() -> None:
    envelope = EventEnvelope.new(
        "usage.recorded.v1", producer="runtime", tenant_id=TENANT, data={"usage_id": "u1"}
    )
    assert (envelope.type, envelope.version) == ("usage.recorded", 1)
    assert envelope.subject == "events.usage.recorded.v1"
    assert envelope.occurred_at.tzinfo is not None
    assert EventEnvelope.decode(envelope.encode()) == envelope


@pytest.mark.parametrize(
    "ref", ["usage.recorded", "usage.v1", "Usage.recorded.v1", "usage.recorded.v1.x"]
)
def test_rejects_malformed_event_refs(ref: str) -> None:
    with pytest.raises(ValueError, match="invalid event reference"):
        parse_event_ref(ref)


def test_rejects_naive_timestamps_and_unknown_fields() -> None:
    base = {
        "type": "usage.recorded",
        "version": 1,
        "producer": "runtime",
        "tenant_id": str(TENANT),
        "data": {},
    }
    with pytest.raises(ValidationError):
        EventEnvelope.model_validate({**base, "occurred_at": datetime(2026, 12, 18, 12, 0)})
    with pytest.raises(ValidationError):
        EventEnvelope.model_validate(
            {**base, "occurred_at": "2026-12-18T12:00:00Z", "prompt": "do not ship me"}
        )


def test_durable_names_are_unique_per_module_and_event() -> None:
    assert durable_name("finops", "usage.recorded.v1") == "finops__usage_recorded_v1"
    assert durable_name("observability", "usage.recorded.v1") == "observability__usage_recorded_v1"


def test_permissions_allow_only_owned_subjects_and_own_consumers() -> None:
    permissions = broker_permissions("finops", publishes=[], consumes=["usage.recorded.v1"])
    assert permissions["subscribe"] == {"allow": ["_INBOX_finops.>"]}
    assert permissions["publish"]["allow"] == [
        "$JS.API.INFO",
        "$JS.API.STREAM.INFO.EVENTS",
        "$JS.API.CONSUMER.CREATE.EVENTS.finops__usage_recorded_v1.events.usage.recorded.v1",
        "$JS.API.CONSUMER.INFO.EVENTS.finops__usage_recorded_v1",
        "$JS.API.CONSUMER.MSG.NEXT.EVENTS.finops__usage_recorded_v1",
        "$JS.ACK.EVENTS.finops__usage_recorded_v1.>",
    ]


def _registry() -> Registry:
    resources = [
        Resource.from_contents(json.loads(path.read_text()))
        for path in CONTRACTS.glob("*/v*/schema.json")
    ]
    return Registry().with_resources((resource.id(), resource) for resource in resources)  # type: ignore[misc]


def _examples() -> list[Path]:
    return sorted(CONTRACTS.glob("*/v*/examples/*.json"))


def test_contract_examples_exist() -> None:
    assert len(_examples()) >= 8


@pytest.mark.parametrize("example", _examples(), ids=lambda p: f"{p.parts[-4]}/{p.parts[-3]}")
def test_contract_examples_match_schema_and_envelope_model(example: Path) -> None:
    schema_path = example.parents[1] / "schema.json"
    schema = json.loads(schema_path.read_text())
    payload = json.loads(example.read_text())
    Draft202012Validator(schema, registry=_registry()).validate(payload)
    envelope = EventEnvelope.model_validate(payload)
    assert envelope.subject == schema["x-subject"]
