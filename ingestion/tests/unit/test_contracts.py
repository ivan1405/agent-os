"""The manifest and the HTTP contract agree with each other and with the shared schemas."""

import json
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

MODULE = Path(__file__).resolve().parents[2]
CONTRACTS = MODULE.parent / "contracts"


def test_manifest_matches_module_schema_and_lists_owned_events() -> None:
    manifest = yaml.safe_load((MODULE / "module.yaml").read_text())
    schema = json.loads((CONTRACTS / "modules" / "module.schema.json").read_text())
    Draft202012Validator(schema).validate(manifest)
    assert (manifest["kind"], manifest["profile"], manifest["entitlement"]) == (
        "optional",
        "ingestion",
        "ingestion",
    )
    assert manifest["events"]["publishes"] == [
        "session.imported.v1",
        "usage.attributed.v1",
        "usage.recorded.v1",
    ]
    for ref in manifest["events"]["publishes"]:
        name, version = ref.rsplit(".v", 1)
        assert (CONTRACTS / "events" / name / f"v{version}" / "schema.json").is_file()


def test_every_public_path_uses_the_manifest_prefix_and_names_a_manifest_action() -> None:
    manifest = yaml.safe_load((MODULE / "module.yaml").read_text())
    actions = {action["id"] for action in manifest["actions"]}
    spec = yaml.safe_load((CONTRACTS / "http" / "ingestion" / "v1" / "openapi.yaml").read_text())
    named: set[str] = set()
    for path, operations in spec["paths"].items():
        assert path.startswith(("/api/v1/ingestion/", "/internal/v1/"))
        for method, operation in operations.items():
            if method == "parameters":
                continue
            named |= {
                word.strip("`.,")
                for word in operation.get("description", "").split()
                if word.startswith("`ingestion.")
            }
    assert named == actions
