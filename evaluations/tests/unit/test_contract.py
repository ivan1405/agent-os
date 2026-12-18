"""The served API matches contracts/http/evaluations/v1/openapi.yaml."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel

from agentos_evaluations.api import schemas
from agentos_evaluations.domain.checks import CHECKS, Change
from agentos_evaluations.domain.model import CaseStatus, Outcome, RunMode

CONTRACT = Path(__file__).resolve().parents[3] / "contracts/http/evaluations/v1/openapi.yaml"
SPEC: dict[str, Any] = yaml.safe_load(CONTRACT.read_text())
COMPONENTS: dict[str, Any] = SPEC["components"]["schemas"]

MODELS: dict[str, type[BaseModel]] = {
    "DatasetInput": schemas.DatasetIn,
    "DatasetUpdate": schemas.DatasetUpdateIn,
    "Dataset": schemas.DatasetOut,
    "DatasetPage": schemas.DatasetPage,
    "Check": schemas.CheckIn,
    "CaseInput": schemas.CaseIn,
    "Case": schemas.CaseOut,
    "CaseList": schemas.CaseList,
    "CheckInfo": schemas.CheckInfo,
    "CheckList": schemas.CheckList,
    "SuppliedOutput": schemas.SuppliedOutput,
    "RunInput": schemas.RunIn,
    "Issue": schemas.IssueOut,
    "CaseResult": schemas.CaseResultOut,
    "RunSummary": schemas.RunSummaryOut,
    "Run": schemas.RunOut,
    "RunPage": schemas.RunPage,
    "CaseChange": schemas.CaseChangeOut,
    "Comparison": schemas.ComparisonOut,
}


def test_routes_match_contract(app_openapi: dict[str, Any]) -> None:
    def operations(paths: dict[str, Any]) -> set[tuple[str, str]]:
        return {
            (path, method)
            for path, item in paths.items()
            for method in item
            if method in {"get", "post", "put", "patch", "delete"}
            and not path.startswith("/health")
        }

    assert operations(app_openapi["paths"]) == operations(SPEC["paths"])


@pytest.mark.parametrize("name", sorted(MODELS))
def test_schema_fields_match_contract(name: str) -> None:
    component = COMPONENTS[name]
    model = MODELS[name]
    assert set(model.model_fields) == set(component["properties"])
    required = {field for field, info in model.model_fields.items() if info.is_required()}
    assert required == set(component.get("required", []))


@pytest.mark.parametrize(
    ("name", "enum"),
    [("RunMode", RunMode), ("Outcome", Outcome), ("CaseStatus", CaseStatus), ("Change", Change)],
)
def test_enums_match_contract(name: str, enum: type[Any]) -> None:
    assert COMPONENTS[name]["enum"] == [member.value for member in enum]


def test_documented_checks_exist() -> None:
    assert sorted(CHECKS) == [("exact_match", 1), ("structured_fields", 1)]
    assert "exact_match@1" in SPEC["info"]["description"]
    assert "structured_fields@1" in SPEC["info"]["description"]
