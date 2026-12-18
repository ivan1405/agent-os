# /// script
# requires-python = ">=3.13"
# dependencies = ["jsonschema>=4.23,<5", "pyyaml>=6,<7"]
# ///
"""Validate every <module>/module.yaml and print the module catalog as JSON.

    uv run infrastructure/scripts/catalog.py            # validate and print the catalog
    uv run infrastructure/scripts/catalog.py --check            # validate only
    uv run infrastructure/scripts/catalog.py --write            # validate and update contracts/modules/catalog.json
    uv run infrastructure/scripts/catalog.py --check-catalog    # validate and fail if catalog.json is stale
"""

import json
import sys
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "contracts/modules/catalog.json"


def load_manifests(root: Path) -> list[dict]:
    schema = json.loads((root / "contracts/modules/module.schema.json").read_text())
    validator = Draft202012Validator(schema)
    manifests: list[dict] = []
    errors: list[str] = []
    for path in sorted(root.glob("*/module.yaml")):
        manifest = yaml.safe_load(path.read_text())
        for error in validator.iter_errors(manifest):
            location = "/".join(str(part) for part in error.absolute_path) or "<root>"
            errors.append(f"{path.relative_to(root)}: {location}: {error.message}")
        if isinstance(manifest, dict) and manifest.get("id") != path.parent.name:
            errors.append(f"{path.relative_to(root)}: id must equal the directory name")
        manifests.append(manifest)
    errors += cross_checks(manifests, root)
    if errors:
        raise SystemExit("\n".join(errors))
    return manifests


def cross_checks(manifests: list[dict], root: Path) -> list[str]:
    errors: list[str] = []
    ids = {m.get("id") for m in manifests}
    prefixes: dict[str, str] = {}
    actions: dict[str, str] = {}
    events = {p.parent.parent.name + "." + p.parent.name for p in root.glob("contracts/events/*/v*/schema.json")}
    for manifest in manifests:
        module = manifest.get("id")
        for dependency in manifest["dependencies"]["required"] + manifest["dependencies"]["optional"]:
            if dependency not in ids:
                errors.append(f"{module}: depends on unknown module {dependency}")
        for route in manifest["routes"]:
            owner = prefixes.setdefault(route["prefix"], module)
            if owner != module:
                errors.append(f"{module}: route {route['prefix']} already claimed by {owner}")
        for action in manifest["actions"]:
            if not action["id"].startswith(f"{module}."):
                errors.append(f"{module}: action {action['id']} must start with '{module}.'")
            owner = actions.setdefault(action["id"], module)
            if owner != module:
                errors.append(f"{module}: action {action['id']} duplicated in {owner}")
        for ref in manifest["events"]["publishes"] + manifest["events"]["consumes"]:
            if ref not in events:
                errors.append(f"{module}: event {ref} has no schema in contracts/events")
    return errors


def main() -> None:
    manifests = load_manifests(ROOT)
    rendered = json.dumps({"schema_version": 1, "modules": manifests}, indent=2) + "\n"
    if "--write" in sys.argv:
        CATALOG.write_text(rendered)
        print(f"wrote {len(manifests)} modules to {CATALOG.relative_to(ROOT)}")
    elif "--check" in sys.argv:
        print(f"{len(manifests)} module manifests valid")
    elif "--check-catalog" in sys.argv:
        if not CATALOG.exists() or CATALOG.read_text() != rendered:
            raise SystemExit(
                f"{CATALOG.relative_to(ROOT)} is stale; run uv run infrastructure/scripts/catalog.py --write"
            )
        print(f"{len(manifests)} module manifests valid; catalog up to date")
    else:
        sys.stdout.write(rendered)


if __name__ == "__main__":
    main()
