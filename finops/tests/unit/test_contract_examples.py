import json
from pathlib import Path

import pytest
from agentos_messaging import EventEnvelope

from agentos_finops.application.ingest import LicenseChangedV1
from agentos_finops.domain.usage import UsageRecordedV1

CONTRACTS = Path(__file__).resolve().parents[3] / "contracts" / "events"
EXAMPLES = {
    "usage.recorded": UsageRecordedV1,
    "license.changed": LicenseChangedV1,
}


@pytest.mark.parametrize(
    "path",
    sorted(
        path
        for event in EXAMPLES
        for path in (CONTRACTS / event / "v1" / "examples").glob("*.json")
    ),
    ids=lambda path: f"{path.parents[2].name}/{path.name}",
)
def test_consumed_contract_examples_parse(path: Path) -> None:
    envelope = EventEnvelope.model_validate(json.loads(path.read_text()))
    parsed = EXAMPLES[envelope.type].model_validate(envelope.data)
    assert (
        parsed.model_dump(mode="json", exclude_none=True).items()
        <= {
            **envelope.data,
            **parsed.model_dump(mode="json", exclude_none=True),
        }.items()
    )
