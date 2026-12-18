"""Validate emitted events against the JSON Schemas in contracts/events."""

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

EVENTS = Path(__file__).resolve().parents[2] / "contracts" / "events"


def _registry() -> Registry[Any]:
    envelope = json.loads((EVENTS / "envelope" / "v1" / "schema.json").read_text())
    return Registry().with_resource(envelope["$id"], Resource.from_contents(envelope))


def validate_event(payload: dict[str, Any]) -> None:
    schema_path = EVENTS / payload["type"] / f"v{payload['version']}" / "schema.json"
    schema = json.loads(schema_path.read_text())
    Draft202012Validator(schema, registry=_registry(), format_checker=FormatChecker()).validate(
        payload
    )
