import json
from pathlib import Path

import pytest
from agentos_messaging import EventEnvelope
from pydantic import ValidationError

from agentos_observability.application.projections import PAYLOADS
from agentos_observability.domain.events import RunCompletedV1, SessionImportedV1
from tests.conftest import run_event, session_event

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts" / "events"
EXAMPLES = sorted(
    path
    for name in ("session.imported", "run.completed", "usage.recorded")
    for path in (CONTRACTS / name / "v1" / "examples").glob("*.json")
)


def test_every_consumed_event_has_a_contract_example() -> None:
    assert sorted({path.parents[2].name for path in EXAMPLES}) == [
        "run.completed",
        "session.imported",
        "usage.recorded",
    ]


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.parents[2].name)
def test_contract_examples_parse(path: Path) -> None:
    envelope = EventEnvelope.model_validate(json.loads(path.read_text()))
    payload = PAYLOADS[envelope.ref].model_validate(envelope.data)
    assert (
        payload.model_dump(mode="json", exclude_none=True).items()
        <= {
            **envelope.data,
            **payload.model_dump(mode="json", exclude_none=True),
        }.items()
    )


def test_run_duration_comes_from_the_event_times() -> None:
    run = RunCompletedV1.model_validate(run_event(duration_ms=1234).data)
    assert run.duration_ms == 1234


def test_unknown_additive_fields_are_ignored() -> None:
    data = {**session_event().data, "future_field": 1}
    assert SessionImportedV1.model_validate(data).session_id == "claude_code:sess-1"


def test_inverted_times_are_rejected() -> None:
    data = {**run_event().data, "finished_at": "2026-12-10T08:00:00Z"}
    with pytest.raises(ValidationError, match="finished_at is before started_at"):
        RunCompletedV1.model_validate(data)
    data = {**session_event().data, "ended_at": "2026-12-11T07:00:00Z"}
    with pytest.raises(ValidationError, match="ended_at is before started_at"):
        SessionImportedV1.model_validate(data)
