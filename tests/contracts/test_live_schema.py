"""A running service's FastAPI schema matches its reviewed contract (no contract drift)."""

import json
import os

import pytest

from agentos_tests import openapi
from agentos_tests.compose import ComposeProject
from agentos_tests.params import each
from agentos_tests.repo import Module, load_modules, module_contract, root_compose_file
from agentos_tests.skips import missing_contracts

PROJECT = os.environ.get("AGENTOS_TEST_PROJECT")
NO_MODULES = "no <module>/module.yaml on this branch yet; manifests arrive with workstreams A-G"
FETCH = (
    "import sys, urllib.request; sys.stdout.write(urllib.request.urlopen("
    "'http://127.0.0.1:8000/openapi.json', timeout=5).read().decode())"
)


@pytest.mark.parametrize("module", each(load_modules(), lambda module: module.id, NO_MODULES))
def test_live_openapi_matches_reviewed_contract(module: Module) -> None:
    reason = missing_contracts((module.id,))
    if reason:
        pytest.skip(reason)
    if not PROJECT:
        pytest.skip(
            "set AGENTOS_TEST_PROJECT to a running Compose project "
            '(for example `agentos` after `make up PROFILES="*"`) to compare live schemas'
        )
    project = ComposeProject(PROJECT, files=[root_compose_file()])
    if module.id not in project.running():
        pytest.skip(f"{module.id} is not running in Compose project {PROJECT}")
    live = json.loads(project.exec(module.id, "python", "-c", FETCH).stdout)
    assert openapi.drift(openapi.load(module_contract(module.id)), live) == []
