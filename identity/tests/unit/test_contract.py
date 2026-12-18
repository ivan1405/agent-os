import yaml

from agentos_identity.cli import render_openapi
from tests.conftest import MANIFEST, REPO_ROOT

CONTRACT = REPO_ROOT / "contracts/http/identity/v1/openapi.yaml"


def test_openapi_contract_is_current() -> None:
    assert render_openapi(MANIFEST) == CONTRACT.read_text(), (
        "regenerate with: uv run agentos-identity openapi > ../contracts/http/identity/v1/openapi.yaml"
    )


def test_public_paths_stay_under_manifest_prefixes() -> None:
    manifest = yaml.safe_load(MANIFEST.read_text())
    prefixes = [route["prefix"] for route in manifest["routes"]]
    paths = yaml.safe_load(CONTRACT.read_text())["paths"]
    public = sorted(path for path in paths if not path.startswith("/internal/"))
    assert public == [
        "/api/v1/auth/login",
        "/api/v1/auth/logout",
        "/api/v1/auth/refresh",
        "/api/v1/auth/switch-tenant",
        "/api/v1/identity/members",
        "/api/v1/identity/members/{user_id}",
        "/api/v1/identity/tenants",
        "/api/v1/me",
        "/api/v1/tenants/current/approval-requirements",
    ]
    for path in public:
        assert any(path == prefix or path.startswith(prefix + "/") for prefix in prefixes), path
    assert sorted(path for path in paths if path.startswith("/internal/")) == [
        "/internal/v1/jwks",
        "/internal/v1/service-tokens",
        "/internal/v1/tenants/{tenant_id}/approval-requirements",
    ]
