import json
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

import pytest
import yaml

from agentos_tests.compose import ComposeProject, compose_files
from agentos_tests.synthetic import finops_manifest, registry_manifest

PROVISIONERS = ("secrets-init", "postgres-provision", "nats-provision")


@pytest.fixture
def stack() -> Iterator[Callable[..., ComposeProject]]:
    """Isolated Compose projects (unique names, loopback ports), removed with their volumes."""
    started: list[ComposeProject] = []

    def make(files: Sequence[Path] | None = None) -> ComposeProject:
        project = ComposeProject.isolated("deployment", files=files)
        started.append(project)
        return project

    yield make
    for project in started:
        project.down()


@pytest.fixture
def synthetic_catalog_files(tmp_path: Path) -> list[Path]:
    """compose.yaml plus a test-only overlay that provisions a synthetic two-module catalog.

    Provisioning reads AGENTOS_CATALOG, so the overlay mounts a catalog with two stateful
    modules (registry, finops) without touching contracts/modules/catalog.json.
    """
    catalog = tmp_path / "catalog.json"
    catalog.write_text(
        json.dumps({"schema_version": 1, "modules": [registry_manifest(), finops_manifest()]})
    )
    catalog.chmod(0o644)
    service = {
        "environment": {"AGENTOS_CATALOG": "/test/catalog.json"},
        "configs": [{"source": "test-catalog", "target": "/test/catalog.json"}],
    }
    overlay = tmp_path / "compose.catalog.yaml"
    overlay.write_text(
        yaml.safe_dump(
            {
                "configs": {"test-catalog": {"file": str(catalog)}},
                "services": {name: service for name in PROVISIONERS},
            }
        )
    )
    return [*compose_files(), overlay]
