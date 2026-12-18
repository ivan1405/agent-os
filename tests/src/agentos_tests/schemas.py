"""JSON Schema loading with the event envelope resolvable by $id."""

from functools import cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from agentos_tests.repo import REPO_ROOT, EventContract, read_json


@cache
def event_registry(root: Path = REPO_ROOT) -> Registry[Any]:
    resources = []
    for path in sorted(root.glob("contracts/events/*/v*/schema.json")):
        schema = read_json(path)
        resources.append((schema["$id"], Resource.from_contents(schema, DRAFT202012)))
    return Registry[Any]().with_resources(resources)


def validator(
    schema: dict[str, Any], registry: Registry[Any] | None = None
) -> Draft202012Validator:
    return Draft202012Validator(
        schema,
        registry=registry if registry is not None else event_registry(),
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


def event_errors(contract: EventContract, payload: Any) -> list[str]:
    return [
        f"{'/'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
        for error in validator(contract.schema()).iter_errors(payload)
    ]


def walk_properties(schema: Any, path: str = "") -> list[tuple[str, str, dict[str, Any]]]:
    """Every (path, name, subschema) declared under `properties` at any depth."""
    found: list[tuple[str, str, dict[str, Any]]] = []
    if isinstance(schema, dict):
        for name, sub in (schema.get("properties") or {}).items():
            if isinstance(sub, dict):
                found.append((f"{path}.{name}" if path else name, name, sub))
                found += walk_properties(sub, f"{path}.{name}" if path else name)
        for key in ("items", "additionalProperties"):
            if isinstance(schema.get(key), dict):
                found += walk_properties(schema[key], f"{path}[]")
        for key in ("allOf", "anyOf", "oneOf"):
            for sub in schema.get(key) or []:
                found += walk_properties(sub, path)
    return found


def declared_types(schema: dict[str, Any]) -> set[str]:
    """Types a property may take, following anyOf/oneOf branches."""
    types: set[str] = set()
    value = schema.get("type")
    if isinstance(value, str):
        types.add(value)
    elif isinstance(value, list):
        types.update(str(item) for item in value)
    for key in ("anyOf", "oneOf"):
        for sub in schema.get(key) or []:
            if isinstance(sub, dict):
                types |= declared_types(sub)
    return types
