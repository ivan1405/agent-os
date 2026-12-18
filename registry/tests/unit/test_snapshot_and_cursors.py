import hashlib

import pytest

from agentos_registry.application.cursors import Cursors
from agentos_registry.application.errors import BadRequest
from agentos_registry.domain.lifecycle import can_transition
from agentos_registry.domain.model import Lifecycle
from agentos_registry.domain.snapshot import build_snapshot, digest, public_view

SNAPSHOT = build_snapshot(
    instructions="Classify the invoice.",
    model={"provider": "openai", "name": "gpt-4.1-mini", "parameters": {}},
    tools=["files.read"],
    input_schema={"type": "object"},
    pricing_ref=None,
    endpoint=None,
    capabilities=["Invoice triage"],
    external_version=None,
)


def test_digest_is_stable_and_independent_of_key_order() -> None:
    reordered = dict(reversed(list(SNAPSHOT.items())))
    assert digest(SNAPSHOT) == digest(reordered)
    assert digest(SNAPSHOT) == (
        "sha256:"
        + hashlib.sha256(
            b'{"capabilities":["Invoice triage"],"endpoint":null,"external_version":null,'
            b'"input_schema":{"type":"object"},"instructions":"Classify the invoice.",'
            b'"model":{"name":"gpt-4.1-mini","parameters":{},"provider":"openai"},'
            b'"pricing_ref":null,"tools":["files.read"]}'
        ).hexdigest()
    )


def test_public_view_never_contains_instructions() -> None:
    view = public_view(SNAPSHOT)
    assert "instructions" not in view
    assert view["has_instructions"] is True
    assert view["tools"] == ["files.read"]


def test_cursor_round_trip_and_tampering() -> None:
    cursors = Cursors(b"k" * 32)
    token = cursors.encode("agents:tenant-a", ["2026-12-18T12:00:00+00:00", "id-1"])
    assert cursors.decode("agents:tenant-a", token) == ["2026-12-18T12:00:00+00:00", "id-1"]
    with pytest.raises(BadRequest):
        cursors.decode("agents:tenant-b", token)
    body, _, signature = token.partition(".")
    with pytest.raises(BadRequest):
        cursors.decode("agents:tenant-a", f"{body}x.{signature}")


@pytest.mark.parametrize(
    ("current", "target", "allowed"),
    [
        (Lifecycle.DRAFT, Lifecycle.ACTIVE, True),
        (Lifecycle.DRAFT, Lifecycle.RETIRED, False),
        (Lifecycle.ACTIVE, Lifecycle.DEPRECATED, True),
        (Lifecycle.DEPRECATED, Lifecycle.ACTIVE, True),
        (Lifecycle.RETIRED, Lifecycle.ACTIVE, False),
        (Lifecycle.ACTIVE, Lifecycle.DRAFT, False),
    ],
)
def test_lifecycle_transitions(current: Lifecycle, target: Lifecycle, allowed: bool) -> None:
    assert can_transition(current, target) is allowed
