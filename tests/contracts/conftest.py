import shutil
from typing import Any

import pytest

from agentos_tests.compose import ALL_PROFILES, ComposeProject
from agentos_tests.repo import root_compose_file


@pytest.fixture(scope="session")
def compose_model() -> dict[str, Any]:
    """The assembled model with every profile, as `docker compose --profile "*" config` sees it."""
    if shutil.which("docker") is None:
        pytest.skip("needs the docker CLI with Compose 2.30+ to assemble compose.yaml")
    if not root_compose_file().is_file():
        pytest.skip("root compose.yaml is not on this branch (lead, integration@194f7bc)")
    # The reviewed root file only: compose.test.yaml is a test-runner overlay, not the shipped model.
    project = ComposeProject("agentos-test-contracts", files=[root_compose_file()])
    return project.config(profiles=ALL_PROFILES)
