import json

import yaml

from agentos_api_gateway.cli import render_openapi
from agentos_api_gateway.schemas import CapabilitiesOut, ModuleCapabilityOut
from tests.conftest import REPO

CONTRACT = REPO / "contracts/http/api-gateway/v1/openapi.yaml"
EXAMPLE = REPO / "contracts/auth/capabilities.example.json"


def test_committed_contract_matches_the_app() -> None:
    assert render_openapi() == CONTRACT.read_text()


def test_contract_exposes_only_capabilities() -> None:
    document = yaml.safe_load(CONTRACT.read_text())
    assert list(document["paths"]) == ["/api/v1/me/capabilities"]
    assert list(document["paths"]["/api/v1/me/capabilities"]) == ["get"]


def test_response_is_a_superset_of_the_shared_example() -> None:
    example = json.loads(EXAMPLE.read_text())
    assert set(example) <= set(CapabilitiesOut.model_fields)
    for item in example["modules"]:
        assert set(item) <= set(ModuleCapabilityOut.model_fields)
