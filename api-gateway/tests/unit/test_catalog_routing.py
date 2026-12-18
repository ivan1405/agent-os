from pathlib import Path

import httpx
import pytest
from agentos_service_kit import ApiError

from agentos_api_gateway.catalog import Catalog
from agentos_api_gateway.config import Settings
from agentos_api_gateway.gateway import Gateway
from agentos_api_gateway.main import assemble


def gateway_for(catalog: Catalog, tmp_path: Path, **overrides: object) -> Gateway:
    (tmp_path / "service_secret").write_text("synthetic-gateway-secret")
    settings = Settings(secrets_dir=tmp_path, **overrides)  # type: ignore[arg-type]
    client = httpx.AsyncClient()
    gateway, _ = assemble(settings, catalog, client, client)
    return gateway


def test_routes_match_whole_segments_and_prefer_the_longest_prefix(catalog: Catalog) -> None:
    paths = [
        "/api/v1/me",
        "/api/v1/me/capabilities",
        "/api/v1/meta",
        "/api/v1/registry/agents/42",
        "/api/v1/registryx",
        "/api/v1/auth/login",
        "/mcp/v1/sse",
        "/mcp",
    ]
    resolved = []
    for path in paths:
        route = catalog.route(path)
        resolved.append((route.module.id, route.public) if route else None)
    assert resolved == [
        ("identity", False),
        ("api-gateway", False),
        None,
        ("registry", False),
        None,
        ("identity", True),
        ("distribution", True),
        None,
    ]


def test_modules_carry_upstreams_and_gating(catalog: Catalog) -> None:
    assert [(m.id, m.upstream, m.gated) for m in catalog.modules] == [
        ("api-gateway", "http://api-gateway:8000", False),
        ("distribution", "http://distribution:8000", True),
        ("evaluations", "http://evaluations:8000", False),
        ("finops", "http://finops:8000", True),
        ("identity", "http://identity:8000", False),
        ("licensing", "http://licensing:8000", False),
        ("registry", "http://registry:8000", False),
    ]


def test_resolution_of_every_kind_of_path(catalog: Catalog, tmp_path: Path) -> None:
    gateway = gateway_for(catalog, tmp_path)
    targets = [
        gateway.resolve(path)
        for path in ("/api/v1/registry/agents", "/api/v1/auth/login", "/mcp", "/agents/7", "/")
    ]
    assert [(t.name, t.base, t.public) for t in targets] == [
        ("registry", "http://registry:8000", False),
        ("identity", "http://identity:8000", True),
        ("distribution", "http://distribution:8000", True),
        ("frontend", "http://frontend:8000", True),
        ("frontend", "http://frontend:8000", True),
    ]


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/internal/v1/jwks", 404, "not_found"),
        ("/internal", 404, "not_found"),
        ("/Internal/v1/service-tokens", 404, "not_found"),
        ("/api/v2/unknown", 404, "not_found"),
        ("/health/other", 404, "not_found"),
        ("/api/v1/me/capabilities/extra", 405, "bad_request"),
    ],
)
def test_paths_the_gateway_refuses(
    catalog: Catalog, tmp_path: Path, path: str, status: int, code: str
) -> None:
    gateway = gateway_for(catalog, tmp_path)
    with pytest.raises(ApiError) as caught:
        gateway.resolve(path)
    assert (caught.value.status, caught.value.code) == (status, code)


def test_without_a_frontend_other_paths_are_not_found(catalog: Catalog, tmp_path: Path) -> None:
    gateway = gateway_for(catalog, tmp_path, frontend_url=None)
    with pytest.raises(ApiError) as caught:
        gateway.resolve("/registry")
    assert caught.value.status == 404


def test_mcp_without_distribution_in_the_catalog_uses_the_configured_url(tmp_path: Path) -> None:
    gateway = gateway_for(Catalog((), ()), tmp_path, distribution_url="http://dist.test:9000")
    target = gateway.resolve("/mcp")
    assert (target.name, target.base, target.public) == (
        "distribution",
        "http://dist.test:9000",
        True,
    )
