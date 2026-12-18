"""Argument validation against a version's input schema and size bounds for results."""

import json
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

MAX_VIOLATIONS = 20


class InvalidInputSchemaError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Violation:
    """Names the failing field and rule, never the rejected value."""

    field: str
    issue: str


@dataclass(frozen=True, slots=True)
class BoundedOutput:
    output: Any
    truncated: bool
    size_bytes: int
    preview: str | None


def json_size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def validate_arguments(
    schema: dict[str, Any], arguments: dict[str, Any], *, max_bytes: int
) -> list[Violation]:
    if json_size(arguments) > max_bytes:
        return [Violation("input", f"exceeds {max_bytes} bytes")]
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise InvalidInputSchemaError("the version's input schema is invalid") from exc
    validator = Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)
    violations: list[Violation] = []
    errors = sorted(validator.iter_errors(arguments), key=lambda e: [str(p) for p in e.path])
    for error in errors:
        path = ".".join(["input", *(str(part) for part in error.absolute_path)])
        if error.validator == "required" and isinstance(error.instance, dict):
            names = error.validator_value if isinstance(error.validator_value, list) else []
            violations += [
                Violation(f"{path}.{name}", "is required")
                for name in names
                if name not in error.instance
            ]
            continue
        violations.append(Violation(path, f"violates '{error.validator}'"))
    return violations[:MAX_VIOLATIONS]


def bound_output(value: Any, max_bytes: int) -> BoundedOutput:
    if value is None:
        return BoundedOutput(None, False, 0, None)
    raw = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
    if len(raw) <= max_bytes:
        return BoundedOutput(value, False, len(raw), None)
    preview = raw[:max_bytes].decode("utf-8", errors="ignore")
    return BoundedOutput(None, True, len(raw), preview)
