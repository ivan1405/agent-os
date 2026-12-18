from pathlib import Path

import yaml

from agentos_observability.main import create_app

CONTRACT = Path(__file__).resolve().parents[3] / "contracts/http/observability/v1/openapi.yaml"


def test_committed_contract_matches_the_service() -> None:
    """Regenerate with `uv run agentos-observability openapi --output <contract>`."""
    assert yaml.safe_load(CONTRACT.read_text()) == create_app().openapi()


def test_every_public_route_is_versioned_and_documents_errors() -> None:
    document = create_app().openapi()
    public = {path for path in document["paths"] if not path.startswith("/health/")}
    assert all(path.startswith("/api/v1/observability/") for path in public)
    operations = [op for path in public for op in document["paths"][path].values()]
    assert len(operations) == 12
    assert all({"401", "403", "404", "422", "503"} <= set(op["responses"]) for op in operations)
