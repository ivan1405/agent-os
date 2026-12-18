"""Versioned deterministic checks and run scoring. Pure functions.

A check is identified by (kind, version); a version never changes behaviour once released, so a
stored result can always be explained by the check that produced it.
"""

import json
import re
from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Final, Protocol
from uuid import UUID

from agentos_evaluations.domain.model import CaseStatus, Issue, Outcome, Summary

MISSING: Final = object()
_PATH = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_FOUR_PLACES = Decimal("0.0001")


class Check(Protocol):
    kind: str
    version: int
    description: str

    def validate(self, spec: Mapping[str, Any]) -> list[Issue]: ...

    def score(self, spec: Mapping[str, Any], output: Any) -> tuple[CaseStatus, list[Issue]]: ...


def _unknown_keys(spec: Mapping[str, Any], allowed: set[str]) -> list[Issue]:
    return [Issue(f"check.{key}", "unknown") for key in sorted(set(spec) - allowed)]


class ExactMatchV1:
    kind = "exact_match"
    version = 1
    description = "The text output equals `expected` (optionally trimmed and case-insensitive)."

    def validate(self, spec: Mapping[str, Any]) -> list[Issue]:
        issues = _unknown_keys(spec, {"expected", "case_sensitive", "trim"})
        if not isinstance(spec.get("expected"), str):
            issues.append(Issue("check.expected", "must be a string"))
        for flag in ("case_sensitive", "trim"):
            if flag in spec and not isinstance(spec[flag], bool):
                issues.append(Issue(f"check.{flag}", "must be a boolean"))
        return issues

    def score(self, spec: Mapping[str, Any], output: Any) -> tuple[CaseStatus, list[Issue]]:
        if not isinstance(output, str):
            return CaseStatus.FAILED, [Issue("output", "not_text")]
        expected = str(spec["expected"])
        if spec.get("trim", True):
            output, expected = output.strip(), expected.strip()
        if not spec.get("case_sensitive", True):
            output, expected = output.casefold(), expected.casefold()
        if output != expected:
            return CaseStatus.FAILED, [Issue("output", "mismatch")]
        return CaseStatus.PASSED, []


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def json_equal(expected: Any, actual: Any) -> bool:
    """JSON equality where 42.5 == 42.50 (Decimal), booleans are not numbers."""
    left, right = _number(expected), _number(actual)
    if left is not None or right is not None:
        return left is not None and right is not None and left == right
    if isinstance(expected, dict) and isinstance(actual, dict):
        return expected.keys() == actual.keys() and all(
            json_equal(expected[key], actual[key]) for key in expected
        )
    if isinstance(expected, list) and isinstance(actual, list):
        return len(expected) == len(actual) and all(
            json_equal(a, b) for a, b in zip(expected, actual, strict=True)
        )
    return type(expected) is type(actual) and bool(expected == actual)


class StructuredFieldsV1:
    kind = "structured_fields"
    version = 1
    description = (
        "The output is a JSON object (or text holding one) and each dotted path in `fields` "
        "equals its expected JSON value. Numbers compare as decimals."
    )

    def validate(self, spec: Mapping[str, Any]) -> list[Issue]:
        issues = _unknown_keys(spec, {"fields"})
        fields = spec.get("fields")
        if not isinstance(fields, dict) or not 1 <= len(fields) <= 50:
            return [*issues, Issue("check.fields", "must be an object with 1 to 50 paths")]
        issues += [Issue(f"check.fields.{p}", "invalid path") for p in fields if not _PATH.match(p)]
        return issues

    def score(self, spec: Mapping[str, Any], output: Any) -> tuple[CaseStatus, list[Issue]]:
        if isinstance(output, str):
            try:
                output = json.loads(output, parse_float=Decimal)
            except ValueError:
                return CaseStatus.FAILED, [Issue("output", "not_json_object")]
        if not isinstance(output, dict):
            return CaseStatus.FAILED, [Issue("output", "not_json_object")]
        issues: list[Issue] = []
        for path, expected in spec["fields"].items():
            current: Any = output
            for part in path.split("."):
                if not isinstance(current, dict) or part not in current:
                    current = MISSING
                    break
                current = current[part]
            if current is MISSING:
                issues.append(Issue(path, "missing"))
            elif not json_equal(expected, current):
                issues.append(Issue(path, "mismatch"))
        return (CaseStatus.FAILED, issues) if issues else (CaseStatus.PASSED, [])


CHECKS: Final[dict[tuple[str, int], Check]] = {
    (check.kind, check.version): check for check in (ExactMatchV1(), StructuredFieldsV1())
}


def validate_check(kind: str, version: int, spec: Mapping[str, Any]) -> list[Issue]:
    check = CHECKS.get((kind, version))
    if check is None:
        return [Issue("check.kind", f"unsupported check {kind}@{version}")]
    return check.validate(spec)


def score_case(
    kind: str, version: int, spec: Mapping[str, Any], output: Any
) -> tuple[CaseStatus, list[Issue]]:
    """Score one case. `MISSING` output (none supplied, or execution failed) is errored, not failed."""
    if output is MISSING:
        return CaseStatus.ERRORED, [Issue("output", "missing")]
    return CHECKS[(kind, version)].score(spec, output)


def summarize(statuses: Iterable[CaseStatus]) -> Summary:
    items = list(statuses)
    total = len(items)
    passed = items.count(CaseStatus.PASSED)
    failed = items.count(CaseStatus.FAILED)
    errored = items.count(CaseStatus.ERRORED)
    rate = (Decimal(passed) / Decimal(total)) if total else Decimal(0)
    outcome = (
        Outcome.FAILED if failed else Outcome.ERROR if errored or not total else Outcome.PASSED
    )
    return Summary(
        total, passed, failed, errored, rate.quantize(_FOUR_PLACES, ROUND_HALF_EVEN), outcome
    )


class Change(StrEnum):
    REGRESSED = "regressed"
    FIXED = "fixed"
    STILL_PASSING = "still_passing"
    STILL_FAILING = "still_failing"
    ADDED = "added"
    REMOVED = "removed"


def compare(
    baseline: Mapping[UUID, CaseStatus], candidate: Mapping[UUID, CaseStatus]
) -> dict[UUID, Change]:
    """Per-case change from the baseline run to the candidate run."""
    changes: dict[UUID, Change] = {}
    for case_id in [*baseline, *(c for c in candidate if c not in baseline)]:
        before, after = baseline.get(case_id), candidate.get(case_id)
        if before is None:
            changes[case_id] = Change.ADDED
        elif after is None:
            changes[case_id] = Change.REMOVED
        elif before is CaseStatus.PASSED:
            changes[case_id] = (
                Change.STILL_PASSING if after is CaseStatus.PASSED else Change.REGRESSED
            )
        else:
            changes[case_id] = Change.FIXED if after is CaseStatus.PASSED else Change.STILL_FAILING
    return changes
