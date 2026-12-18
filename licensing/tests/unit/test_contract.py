import yaml

from agentos_licensing.cli import render_openapi
from tests.conftest import MANIFEST, REPO_ROOT

CONTRACT = REPO_ROOT / "contracts/http/licensing/v1/openapi.yaml"


def test_openapi_contract_is_current() -> None:
    assert render_openapi(MANIFEST) == CONTRACT.read_text(), (
        "regenerate with: uv run agentos-licensing openapi > ../contracts/http/licensing/v1/openapi.yaml"
    )


def test_paths_stay_under_manifest_prefixes_or_internal() -> None:
    manifest = yaml.safe_load(MANIFEST.read_text())
    prefixes = [route["prefix"] for route in manifest["routes"]]
    paths = sorted(yaml.safe_load(CONTRACT.read_text())["paths"])
    assert paths == [
        "/api/v1/licensing/audit",
        "/api/v1/licensing/grants",
        "/api/v1/licensing/grants/{grant_id}",
        "/api/v1/licensing/grants/{grant_id}/reactivate",
        "/api/v1/licensing/grants/{grant_id}/revoke",
        "/api/v1/licensing/grants/{grant_id}/suspend",
        "/api/v1/licensing/modules",
        "/api/v1/licensing/plans",
        "/api/v1/licensing/plans/{plan_id}",
        "/api/v1/licensing/tenant",
        "/internal/v1/entitlements/{tenant_id}",
        "/internal/v1/entitlements/{tenant_id}/{entitlement}",
    ]
    for path in paths:
        if not path.startswith("/internal/"):
            assert any(path.startswith(prefix + "/") or path == prefix for prefix in prefixes)


def test_decision_schema_is_exactly_the_auth_contract() -> None:
    schemas = yaml.safe_load(CONTRACT.read_text())["components"]["schemas"]
    decision = schemas["EntitlementDecisionOut"]
    assert sorted(decision["properties"]) == ["limits", "status", "valid_until"]
    assert decision["properties"]["status"]["enum"] == [
        "active",
        "none",
        "expired",
        "suspended",
        "revoked",
    ]
