"""The served API matches contracts/http/governance/v1/openapi.yaml."""

from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel

from agentos_governance.api import schemas
from agentos_governance.domain.model import ApprovalStatus, DecisionReason, GovernedAction

CONTRACT = Path(__file__).resolve().parents[3] / "contracts/http/governance/v1/openapi.yaml"
SPEC: dict[str, Any] = yaml.safe_load(CONTRACT.read_text())
COMPONENTS: dict[str, Any] = SPEC["components"]["schemas"]

MODELS: dict[str, type[BaseModel]] = {
    "Requirements": schemas.RequirementsOut,
    "PolicyInput": schemas.PolicyIn,
    "PolicyUpdate": schemas.PolicyUpdateIn,
    "Policy": schemas.PolicyOut,
    "PolicyPage": schemas.PolicyPage,
    "ApprovalInput": schemas.ApprovalIn,
    "DecisionInput": schemas.DecisionIn,
    "RevocationInput": schemas.RevocationIn,
    "EvaluationEvidence": schemas.EvaluationEvidenceOut,
    "Approval": schemas.ApprovalOut,
    "ApprovalPage": schemas.ApprovalPage,
    "AuditEvent": schemas.AuditOut,
    "AuditPage": schemas.AuditPage,
    "DecisionQuery": schemas.DecisionQueryIn,
    "DecisionResult": schemas.DecisionOut,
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
    if name.endswith(("Input", "Update", "Query")):
        assert required == set(component.get("required", []))
    else:
        assert set(component.get("required", [])) == set(model.model_fields)


@pytest.mark.parametrize(
    ("name", "enum"),
    [
        ("GovernedAction", GovernedAction),
        ("ApprovalStatus", ApprovalStatus),
        ("DecisionReason", DecisionReason),
    ],
)
def test_enums_match_contract(name: str, enum: type[Any]) -> None:
    assert COMPONENTS[name]["enum"] == [member.value for member in enum]
