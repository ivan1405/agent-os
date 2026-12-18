from decimal import Decimal
from uuid import UUID

import pytest

from agentos_evaluations.domain.checks import (
    MISSING,
    Change,
    compare,
    json_equal,
    score_case,
    summarize,
    validate_check,
)
from agentos_evaluations.domain.model import CaseStatus, Issue, Outcome

P, F, E = CaseStatus.PASSED, CaseStatus.FAILED, CaseStatus.ERRORED
REFUND = {"fields": {"decision": "refund", "refund.amount": 42.5, "refund.currency": "EUR"}}


@pytest.mark.parametrize(
    ("spec", "output", "expected"),
    [
        ({"expected": "Refund approved"}, "Refund approved", (P, [])),
        ({"expected": "Refund approved"}, "  Refund approved\n", (P, [])),
        (
            {"expected": "Refund approved", "trim": False},
            " Refund approved",
            (F, [Issue("output", "mismatch")]),
        ),
        ({"expected": "Refund approved"}, "refund approved", (F, [Issue("output", "mismatch")])),
        ({"expected": "Refund approved", "case_sensitive": False}, "REFUND APPROVED", (P, [])),
        ({"expected": "42"}, 42, (F, [Issue("output", "not_text")])),
    ],
)
def test_exact_match_v1(spec: dict[str, object], output: object, expected: object) -> None:
    status, issues = score_case("exact_match", 1, spec, output)
    assert (status, issues) == expected


def test_structured_fields_compare_numbers_as_decimals() -> None:
    output = '{"decision": "refund", "refund": {"amount": 42.50, "currency": "EUR"}, "extra": 1}'
    assert score_case("structured_fields", 1, REFUND, output) == (P, [])
    as_object = {"decision": "refund", "refund": {"amount": Decimal("42.5"), "currency": "EUR"}}
    assert score_case("structured_fields", 1, REFUND, as_object) == (P, [])


def test_structured_fields_report_paths_not_values() -> None:
    output = {"decision": "deny", "refund": {"currency": "EUR"}}
    status, issues = score_case("structured_fields", 1, REFUND, output)
    assert (status, issues) == (
        F,
        [Issue("decision", "mismatch"), Issue("refund.amount", "missing")],
    )
    assert "deny" not in repr(issues)


@pytest.mark.parametrize("output", ["not json", "[1, 2]", 7, ["refund"]])
def test_structured_fields_need_an_object(output: object) -> None:
    assert score_case("structured_fields", 1, REFUND, output) == (
        F,
        [Issue("output", "not_json_object")],
    )


def test_missing_output_is_errored_not_failed() -> None:
    assert score_case("exact_match", 1, {"expected": "x"}, MISSING) == (
        E,
        [Issue("output", "missing")],
    )


def test_json_equality_rules() -> None:
    assert json_equal(0.1, Decimal("0.10")) is True
    assert json_equal(1, True) is False
    assert json_equal({"a": [1, "x"]}, {"a": [1.0, "x"]}) is True
    assert json_equal({"a": 1}, {"a": 1, "b": 2}) is False
    assert json_equal(None, None) is True


def test_check_specs_are_validated_per_version() -> None:
    assert validate_check("exact_match", 1, {"expected": "ok"}) == []
    assert validate_check("exact_match", 1, {"expected": 3, "trim": "yes", "x": 1}) == [
        Issue("check.x", "unknown"),
        Issue("check.expected", "must be a string"),
        Issue("check.trim", "must be a boolean"),
    ]
    assert validate_check("structured_fields", 1, {"fields": {"a..b": 1}}) == [
        Issue("check.fields.a..b", "invalid path")
    ]
    assert validate_check("structured_fields", 1, {"fields": {}}) == [
        Issue("check.fields", "must be an object with 1 to 50 paths")
    ]
    assert validate_check("exact_match", 2, {"expected": "ok"}) == [
        Issue("check.kind", "unsupported check exact_match@2")
    ]


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([P, P, P], (3, 3, 0, 0, Decimal("1.0000"), Outcome.PASSED)),
        ([P, P, F], (3, 2, 1, 0, Decimal("0.6667"), Outcome.FAILED)),
        ([P, E, P], (3, 2, 0, 1, Decimal("0.6667"), Outcome.ERROR)),
        ([F, E], (2, 0, 1, 1, Decimal("0.0000"), Outcome.FAILED)),
        ([P, P, P, P, P, P, P, F], (8, 7, 1, 0, Decimal("0.8750"), Outcome.FAILED)),
    ],
)
def test_summary(statuses: list[CaseStatus], expected: tuple[object, ...]) -> None:
    s = summarize(statuses)
    assert (s.total, s.passed, s.failed, s.errored, s.pass_rate, s.outcome) == expected
    assert str(s.pass_rate) == str(expected[4])


def test_version_comparison_per_case() -> None:
    a, b, c, d, e = (UUID(int=i) for i in range(1, 6))
    baseline = {a: P, b: P, c: F, d: F, e: P}
    candidate = {a: P, b: F, c: P, d: E, UUID(int=9): P}
    assert compare(baseline, candidate) == {
        a: Change.STILL_PASSING,
        b: Change.REGRESSED,
        c: Change.FIXED,
        d: Change.STILL_FAILING,
        e: Change.REMOVED,
        UUID(int=9): Change.ADDED,
    }
