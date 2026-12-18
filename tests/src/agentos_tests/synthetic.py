"""Synthetic module manifests that satisfy every repository rule (used by self-tests and deployment)."""

from typing import Any


def finops_manifest() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "id": "finops",
        "name": "FinOps",
        "kind": "optional",
        "profile": "finops",
        "version": "0.1.0",
        "description": "Cost estimates, price tables and budgets.",
        "service": {
            "host": "finops",
            "port": 8000,
            "health": "/health/ready",
            "database": True,
            "worker": True,
        },
        "routes": [{"prefix": "/api/v1/finops"}],
        "dependencies": {"required": ["identity", "licensing"], "optional": ["observability"]},
        "entitlement": "finops",
        "actions": [
            {
                "id": "finops.costs.read",
                "description": "Read costs",
                "min_role": "viewer",
                "licensed": True,
            }
        ],
        "events": {"publishes": [], "consumes": ["usage.recorded.v1", "license.changed.v1"]},
        "ui": {"feature": "finops", "label": "Costs", "group": "Operate"},
    }


def registry_manifest() -> dict[str, Any]:
    manifest = finops_manifest()
    manifest.update(
        id="registry",
        name="Registry",
        kind="core",
        profile=None,
        entitlement=None,
        routes=[{"prefix": "/api/v1/registry"}],
        dependencies={"required": ["identity"], "optional": []},
        actions=[
            {"id": "registry.agents.read", "description": "Read agents", "min_role": "viewer"}
        ],
        events={"publishes": ["agent.registered.v1", "agent.version.published.v1"], "consumes": []},
        ui={"feature": "registry", "label": "Registry", "group": "Discover"},
    )
    manifest["service"] = {**manifest["service"], "host": "registry", "worker": False}
    return manifest
