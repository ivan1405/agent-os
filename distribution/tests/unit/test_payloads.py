import pytest

from agentos_distribution.domain.payloads import (
    BoundedOutput,
    InvalidInputSchemaError,
    Violation,
    bound_output,
    validate_arguments,
)

SCHEMA = {
    "type": "object",
    "properties": {
        "topic": {"type": "string", "maxLength": 20},
        "count": {"type": "integer", "minimum": 1},
    },
    "required": ["topic", "count"],
    "additionalProperties": False,
}


def test_valid_arguments_have_no_violations() -> None:
    assert validate_arguments(SCHEMA, {"topic": "invoices", "count": 2}, max_bytes=1024) == []


def test_violations_name_fields_and_rules_but_never_values() -> None:
    violations = validate_arguments(
        SCHEMA, {"count": 0, "password": "synthetic-secret"}, max_bytes=1024
    )
    assert violations == [
        Violation("input.topic", "is required"),
        Violation("input", "violates 'additionalProperties'"),
        Violation("input.count", "violates 'minimum'"),
    ]
    assert "synthetic-secret" not in repr(violations)


def test_oversized_input_is_rejected_before_validation() -> None:
    assert validate_arguments(SCHEMA, {"topic": "x" * 2000, "count": 1}, max_bytes=1024) == [
        Violation("input", "exceeds 1024 bytes")
    ]


def test_violations_are_capped() -> None:
    schema = {"type": "object", "additionalProperties": {"type": "integer"}}
    arguments = {f"field{i:02d}": "text" for i in range(30)}
    assert len(validate_arguments(schema, arguments, max_bytes=4096)) == 20


def test_invalid_schema_is_reported_as_such() -> None:
    with pytest.raises(InvalidInputSchemaError):
        validate_arguments({"type": "no-such-type"}, {}, max_bytes=1024)


def test_small_output_passes_through() -> None:
    assert bound_output({"answer": 42}, 100) == BoundedOutput({"answer": 42}, False, 13, None)


def test_large_output_is_truncated_to_a_preview() -> None:
    bounded = bound_output({"text": "x" * 50}, 20)
    assert bounded == BoundedOutput(None, True, 61, '{"text":"xxxxxxxxxxx')


def test_preview_never_splits_a_character() -> None:
    assert bound_output("ééé", 4) == BoundedOutput(None, True, 8, '"é')


def test_missing_output() -> None:
    assert bound_output(None, 10) == BoundedOutput(None, False, 0, None)
