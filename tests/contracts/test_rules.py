"""The checks above report real violations: each rule is exercised on synthetic input."""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from agentos_tests import openapi
from agentos_tests.compat import breaking_changes
from agentos_tests.compose_checks import global_compose_problems, module_compose_problems
from agentos_tests.imports import cross_module_violations
from agentos_tests.manifests import (
    catalog_problems,
    cross_module_problems,
    manifest_problems,
    project_file_problems,
    schema_errors,
    unpublished_owned_events,
)
from agentos_tests.repo import (
    INFRASTRUCTURE_SERVICES,
    KNOWN_MODULES,
    EventContract,
    Module,
    event_contracts,
)
from agentos_tests.skips import (
    missing_contracts,
    missing_frontend,
    missing_includes,
    missing_modules,
)
from agentos_tests.synthetic import finops_manifest, registry_manifest

DONE = {"condition": "service_completed_successfully"}


# Synthetic event contracts (type, owners, consumers), independent of contracts/events.
SYNTHETIC_EVENTS = [
    ("agent.registered", ["registry"], ["marketplace"]),
    ("agent.version.published", ["registry"], ["marketplace"]),
    ("license.changed", ["licensing"], ["finops"]),
    ("usage.recorded", ["runtime", "ingestion"], ["finops"]),
]


@pytest.fixture(scope="module")
def EVENTS(tmp_path_factory: pytest.TempPathFactory) -> dict[str, EventContract]:
    root = tmp_path_factory.mktemp("events")
    for event_type, owners, consumers in SYNTHETIC_EVENTS:
        schema = {
            "x-owner": owners,
            "x-consumers": consumers,
            "$id": f"https://agent-os.local/{event_type}",
        }
        path = root / "contracts/events" / event_type / "v1/schema.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(schema))
    return {contract.ref: contract for contract in event_contracts(root)}


def module(manifest: dict[str, Any], root: Path = Path("/nonexistent")) -> Module:
    return Module(str(manifest["id"]), root / str(manifest["id"]), manifest)


def test_reference_manifests_satisfy_every_rule(EVENTS: dict[str, EventContract]) -> None:
    finops, registry = module(finops_manifest()), module(registry_manifest())
    assert schema_errors(finops.manifest) == []
    assert schema_errors(registry.manifest) == []
    assert manifest_problems(finops, [finops, registry], EVENTS) == []
    assert manifest_problems(registry, [finops, registry], EVENTS) == []
    assert cross_module_problems([finops, registry]) == []
    assert unpublished_owned_events([finops, registry], EVENTS) == []


def test_schema_rejects_an_optional_module_without_profile() -> None:
    manifest = finops_manifest()
    del manifest["profile"]
    assert schema_errors(manifest) == ["<root>: 'profile' is a required property"]


def test_manifest_rules_name_each_violation(EVENTS: dict[str, EventContract]) -> None:
    manifest = finops_manifest()
    manifest["service"].update(host="costs", health="/healthz")
    manifest["dependencies"]["required"] = ["identity", "observability"]
    manifest["actions"].append(
        {"id": "billing.export", "description": "Export", "min_role": "admin"}
    )
    manifest["events"] = {
        "publishes": ["usage.recorded.v1"],
        "consumes": ["usage.recorded.v1", "agent.registered.v1", "budget.exceeded.v1"],
    }
    finops = module(manifest)
    assert manifest_problems(finops, [finops], EVENTS) == [
        "service.host 'costs' must equal the module id",
        "service.health must be /health/ready",
        "observability is both a required and an optional dependency",
        "required dependency observability is not Core; optional capabilities must degrade",
        "action billing.export must start with 'finops.'",
        "action billing.export of an optional module must be licensed",
        "publishes usage.recorded.v1 but its contract names owners ['runtime', 'ingestion']",
        "consumes agent.registered.v1 but its contract x-consumers omits finops",
        "consumes budget.exceeded.v1, which has no schema in contracts/events",
    ]


def test_core_module_cannot_be_optional_or_licensed(EVENTS: dict[str, EventContract]) -> None:
    manifest = registry_manifest()
    manifest.update(kind="optional", profile="registry", entitlement="registry")
    manifest["actions"][0]["licensed"] = True
    registry = module(manifest)
    assert manifest_problems(registry, [registry], EVENTS) == [
        "kind must be core (brief section 3.6)",
        "core modules are always licensed; entitlement must be null",
        "action registry.agents.read of a core module cannot be licensed",
    ]


def test_overlapping_routes_duplicate_features_and_silent_owners_are_reported(
    EVENTS: dict[str, EventContract],
) -> None:
    finops = module(finops_manifest())
    other = finops_manifest()
    other.update(
        id="observability", profile="observability", routes=[{"prefix": "/api/v1/finops/reports"}]
    )
    registry = registry_manifest()
    registry["events"]["publishes"] = []
    assert cross_module_problems([finops, module(other)]) == [
        "observability route /api/v1/finops/reports overlaps finops route /api/v1/finops",
        "observability ui.feature finops already used by finops",
    ]
    assert unpublished_owned_events([module(registry)], EVENTS) == [
        "registry owns agent.registered.v1 in contracts/events but does not publish it",
        "registry owns agent.version.published.v1 in contracts/events but does not publish it",
    ]


def _write(path: Path, content: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def test_project_file_rules(tmp_path: Path) -> None:
    root = tmp_path
    finops = module(finops_manifest(), root)
    _write(finops.path / "module.yaml")
    _write(finops.path / ".python-version", "3.12\n")
    _write(
        finops.path / "pyproject.toml",
        '[project]\nname = "finops"\nrequires-python = ">=3.12"\n'
        '[tool.uv.sources]\nagentos-registry = { path = "../registry" }\n',
    )
    _write(finops.path / "Dockerfile", "FROM python:3.13-slim-bookworm\nCOPY registry/src /src\n")
    assert project_file_problems(finops, root) == [
        "missing uv.lock",
        "missing compose.yaml",
        "missing README.md",
        "missing src/agentos_finops/__init__.py",
        "missing src/agentos_finops/main.py",
        "missing src/agentos_finops/cli.py",
        "missing tests",
        "missing alembic.ini",
        "missing migrations",
        "missing contracts/http/finops/v1/openapi.yaml",
        "pyproject name 'finops' must be 'agentos-finops'",
        "pyproject requires-python must be >=3.13",
        "pyproject script agentos-finops must be agentos_finops.cli:main",
        "uv source agentos-registry points at ../registry; only ../packages/* is allowed",
        ".python-version must be 3.13",
        "Dockerfile copies registry/src; copy only packages/, contracts/ or finops/",
        "Dockerfile must run as USER 10001",
    ]

    for name in (
        "uv.lock",
        "compose.yaml",
        "README.md",
        "alembic.ini",
        "migrations/env.py",
        "tests/unit/test_x.py",
    ):
        _write(finops.path / name)
    for name in ("__init__.py", "main.py", "cli.py"):
        _write(finops.path / "src/agentos_finops" / name)
    _write(root / "contracts/http/finops/v1/openapi.yaml")
    _write(finops.path / ".python-version", "3.13\n")
    _write(
        finops.path / "pyproject.toml",
        '[project]\nname = "agentos-finops"\nrequires-python = ">=3.13"\n'
        '[project.scripts]\nagentos-finops = "agentos_finops.cli:main"\n'
        '[tool.uv.sources]\nagentos-auth = { path = "../packages/auth" }\n',
    )
    _write(
        finops.path / "Dockerfile",
        "FROM ghcr.io/astral-sh/uv:0.13.17 AS uv\nFROM python:3.13-slim-bookworm\n"
        "COPY --from=uv /uv /usr/local/bin/uv\nCOPY packages/auth packages/auth\n"
        "COPY finops finops\nUSER 10001:10001\n",
    )
    assert project_file_problems(finops, root) == []


def test_catalog_rules() -> None:
    stale = finops_manifest()
    stale["version"] = "0.0.9"
    catalog = {"schema_version": 1, "modules": [stale, {"id": "studio"}]}
    assert catalog_problems(catalog, [module(finops_manifest())]) == [
        "catalog entry for finops differs from finops/module.yaml",
        "catalog lists studio but studio/module.yaml does not exist",
    ]


def _secrets(subpath: str = "finops") -> dict[str, Any]:
    return {
        "type": "volume",
        "source": "secrets",
        "target": "/run/agentos",
        "read_only": True,
        "volume": {"subpath": subpath},
    }


def finops_model() -> dict[str, Any]:
    services: dict[str, Any] = {name: {} for name in INFRASTRUCTURE_SERVICES}
    services["finops-migrate"] = {
        "profiles": ["finops"],
        "depends_on": {"postgres-provision": DONE},
        "volumes": [_secrets()],
    }
    services["finops"] = {
        "profiles": ["finops"],
        "depends_on": {"finops-migrate": DONE, "nats-provision": DONE},
        "healthcheck": {
            "test": [
                "CMD",
                "python",
                "-m",
                "agentos_service_kit.probe",
                "http://127.0.0.1:8000/health/ready",
            ]
        },
        "volumes": [_secrets()],
    }
    services["finops-worker"] = {
        "profiles": ["finops"],
        "depends_on": {"finops-migrate": DONE, "nats-provision": DONE},
        "volumes": [_secrets()],
    }
    return {"services": services}


def test_reference_compose_model_satisfies_every_rule() -> None:
    finops = module(finops_manifest())
    assert module_compose_problems(finops_model(), finops) == []
    assert global_compose_problems(finops_model(), [finops], frontend=False) == []


def test_compose_rules_name_each_violation() -> None:
    model = finops_model()
    service = model["services"]["finops"]
    service.update(
        profiles=[],
        container_name="finops",
        ports=[{"host_ip": "0.0.0.0", "published": "8090", "target": 8000}],  # noqa: S104 (synthetic violation)
        depends_on={"nats-provision": {"condition": "service_started"}, "studio": DONE},
        healthcheck={"test": ["CMD", "true"]},
        volumes=[
            _secrets("registry"),
            {"type": "bind", "source": "/home/user/.claude", "target": "/data"},
        ],
    )
    del model["services"]["finops-worker"]
    model["services"]["debug-shell"] = {"profiles": ["tools"]}
    finops = module(finops_manifest())
    assert module_compose_problems(model, finops) == [
        "finops: profiles [] must be [finops]",
        "finops: fixed container_name breaks isolated projects",
        "finops: only api-gateway publishes host ports",
        "finops: secrets must be mounted read-only with subpath finops",
        "finops: bind mount /home/user/.claude; host mounts belong in an opt-in overlay",
        "finops: depends_on studio, outside infrastructure, Core and itself",
        "finops: healthcheck must probe /health/ready",
        "finops: must wait for nats-provision to complete",
        "finops: must wait for finops-migrate to complete",
        "finops-worker: missing although service.worker is true",
    ]
    assert global_compose_problems(model, [finops], frontend=False) == [
        "debug-shell: not infrastructure and not declared by any module.yaml",
        "debug-shell: profile tools belongs to no optional module",
    ]


def test_openapi_lint_names_each_violation() -> None:
    spec = {
        "openapi": "3.0.3",
        "info": {"version": "1"},
        "paths": {
            "/v1/costs": {
                "get": {
                    "responses": {
                        "500": {
                            "description": "x",
                            "content": {"application/json": {"schema": {"type": "object"}}},
                        }
                    }
                }
            },
            "/api/v1/finops/costs": {
                "get": {
                    "operationId": "listCosts",
                    "responses": {
                        "200": {
                            "description": "ok",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {"total_cost": {"type": "number"}},
                                    }
                                }
                            },
                        }
                    },
                }
            },
        },
    }
    assert openapi.lint(spec, ["/api/v1/finops", "/api/v1/budgets"]) == [
        "openapi must be 3.1.x, found '3.0.3'",
        "info.version must be MAJOR.MINOR.PATCH",
        "GET /v1/costs: paths must start with one of ['/api/v1/', '/internal/v1/', '/mcp']",
        "GET /v1/costs: missing operationId",
        "GET /v1/costs: no 2xx response documented",
        "GET /v1/costs: 500 response must use the common Error schema",
        "GET /v1/costs: not under any module.yaml route prefix ['/api/v1/finops', '/api/v1/budgets']",
        "route prefix /api/v1/budgets has no operation in the contract",
        "paths./api/v1/finops/costs.get.responses.200.content.application/json.schema.total_cost: money must be a decimal string, not ['number']",
    ]


def test_openapi_drift_compares_operations_parameters_and_statuses() -> None:
    contract = {
        "paths": {
            "/api/v1/finops/costs/{team_id}": {
                "get": {
                    "parameters": [
                        {"name": "team_id", "in": "path"},
                        {"name": "from", "in": "query"},
                    ],
                    "responses": {"200": {}},
                }
            },
            "/api/v1/finops/budgets": {"post": {"requestBody": {}, "responses": {"201": {}}}},
        }
    }
    live = {
        "paths": {
            "/api/v1/finops/costs/{team}": {
                "get": {
                    "parameters": [
                        {"name": "team", "in": "path"},
                        {"name": "from", "in": "query"},
                        {"name": "to", "in": "query"},
                    ],
                    "responses": {"200": {}, "422": {}},
                }
            },
            "/api/v1/finops/rates": {"get": {"responses": {"200": {}}}},
            "/health/ready": {"get": {"responses": {"200": {}}}},
        }
    }
    assert openapi.drift(contract, copy.deepcopy(contract)) == []
    assert openapi.drift(contract, live) == [
        "POST /api/v1/finops/budgets: in the contract but not implemented",
        "GET /api/v1/finops/rates: implemented but not in the contract",
        "GET /api/v1/finops/costs/{}: parameters differ (contract [('path', '{}'), ('query', 'from')], "
        "live [('path', '{}'), ('query', 'from'), ('query', 'to')])",
    ]


def test_breaking_changes_flag_incompatible_edits_and_allow_additive_ones() -> None:
    old = {
        "type": "object",
        "required": ["a"],
        "properties": {
            "a": {"type": "string"},
            "b": {"type": ["integer", "null"]},
            "kind": {"enum": ["x", "y"]},
        },
    }
    narrowed = copy.deepcopy(old)
    narrowed.update(required=["a", "c"], additionalProperties=False)
    narrowed["properties"].update(b={"type": "integer"}, kind={"enum": ["x"]}, c={"type": "string"})
    assert breaking_changes(old, narrowed) == [
        "$: newly required ['c']",
        "$: object closed to additional properties",
        "$.b: type narrowed from ['integer', 'null'] to ['integer']",
        "$.kind: enum values removed ['y']",
    ]
    additive = copy.deepcopy(old)
    additive["properties"].update(kind={"enum": ["x", "y", "z"]}, d={"type": "string"})
    assert breaking_changes(old, additive) == []
    removed = copy.deepcopy(old)
    del removed["properties"]["b"]
    assert breaking_changes(old, removed) == ["$.b: property removed"]


def test_openapi_breaking_flags_removed_operations_and_properties() -> None:
    old = {
        "paths": {"/api/v1/finops/costs": {"get": {}}, "/api/v1/finops/rates": {"get": {}}},
        "components": {
            "schemas": {"Cost": {"properties": {"amount": {}, "currency": {}}}, "Rate": {}}
        },
    }
    new = {
        "paths": {"/api/v1/finops/costs": {"get": {}, "post": {}}},
        "components": {"schemas": {"Cost": {"properties": {"amount": {}, "team": {}}}}},
    }
    assert openapi.breaking(old, new) == [
        "GET /api/v1/finops/rates: operation removed",
        "components.schemas.Cost.currency: property removed",
        "components.schemas.Rate: removed",
    ]


def test_cross_module_imports_are_detected(tmp_path: Path) -> None:
    _write(
        tmp_path / "finops/src/agentos_finops/costs.py",
        "import agentos_finops.domain\nfrom agentos_registry.api import x\n",
    )
    _write(tmp_path / "finops/.venv/lib/agentos_registry.py", "import agentos_studio\n")
    _write(
        tmp_path / "packages/auth/src/agentos_auth/keys.py",
        "import importlib\nimportlib.import_module('agentos_identity.tokens')\n",
    )
    _write(tmp_path / "tests/integration/test_x.py", "from agentos_ingestion import parser\n")
    violations = cross_module_violations(tmp_path, KNOWN_MODULES, ["finops"])
    assert [violation.describe(tmp_path) for violation in violations] == [
        "finops/src/agentos_finops/costs.py:2 imports agentos_registry (owned by registry)",
        "packages/auth/src/agentos_auth/keys.py:2 imports agentos_identity (owned by identity)",
        "tests/integration/test_x.py:1 imports agentos_ingestion (owned by ingestion)",
    ]


def test_skip_reasons_name_the_missing_piece_and_its_owner(tmp_path: Path) -> None:
    assert missing_modules(("registry", "finops"), tmp_path) == (
        "needs registry (workstream B), finops (workstream D): <module>/module.yaml is not on this branch yet"
    )
    _write(tmp_path / "registry/module.yaml", "id: registry\n")
    assert missing_modules(("registry",), tmp_path) is None
    assert missing_contracts(("finops",), tmp_path) == (
        "needs reviewed contract contracts/http/finops/v1/openapi.yaml (workstream D); not on this branch yet"
    )
    _write(
        tmp_path / "compose.yaml",
        "include:\n  - infrastructure/compose.yaml\n  - path: ./registry/compose.yaml\n",
    )
    assert missing_includes(("registry",), tmp_path) is None
    assert missing_includes(("registry", "finops"), tmp_path) == (
        "root compose.yaml does not include finops/compose.yaml yet (the lead registers includes)"
    )
    assert missing_frontend(tmp_path) == (
        "needs frontend/package.json (workstream H); the frontend is not on this branch yet"
    )
