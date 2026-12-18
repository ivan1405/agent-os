"""Why a test cannot run yet. Every reason names what is missing and who delivers it."""

from pathlib import Path

import yaml

from agentos_tests.repo import REPO_ROOT, module_contract, module_present

# docs/brief.md section 2 and the lead's workstream assignment.
OWNERS: dict[str, str] = {
    "api-gateway": "workstream A",
    "identity": "workstream A",
    "licensing": "workstream A",
    "registry": "workstream B",
    "marketplace": "workstream B",
    "ingestion": "workstream C",
    "observability": "workstream D",
    "finops": "workstream D",
    "studio": "workstream E",
    "runtime": "workstream E",
    "model-gateway": "workstream E",
    "distribution": "workstream F",
    "evaluations": "workstream G",
    "governance": "workstream G",
    "frontend": "workstream H",
}


def _owner(module_id: str) -> str:
    return OWNERS.get(module_id, "an unassigned workstream")


def compose_includes(root: Path = REPO_ROOT) -> list[str]:
    path = root / "compose.yaml"
    if not path.is_file():
        return []
    document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    entries = document.get("include") or []
    included: list[str] = []
    for entry in entries:
        if isinstance(entry, str):
            included.append(entry)
        elif isinstance(entry, dict):
            value = entry.get("path")
            included += [value] if isinstance(value, str) else [str(item) for item in value or []]
    return [item.removeprefix("./") for item in included]


def missing_modules(module_ids: tuple[str, ...], root: Path = REPO_ROOT) -> str | None:
    missing = [module_id for module_id in module_ids if not module_present(module_id, root)]
    if not missing:
        return None
    detail = ", ".join(f"{module_id} ({_owner(module_id)})" for module_id in missing)
    return f"needs {detail}: <module>/module.yaml is not on this branch yet"


def missing_contracts(module_ids: tuple[str, ...], root: Path = REPO_ROOT) -> str | None:
    missing = [m for m in module_ids if not module_contract(m, root).is_file()]
    if not missing:
        return None
    detail = ", ".join(f"contracts/http/{m}/v1/openapi.yaml ({_owner(m)})" for m in missing)
    return f"needs reviewed contract {detail}; not on this branch yet"


def missing_includes(module_ids: tuple[str, ...], root: Path = REPO_ROOT) -> str | None:
    included = set(compose_includes(root))
    missing = [m for m in module_ids if f"{m}/compose.yaml" not in included]
    if not missing:
        return None
    detail = ", ".join(f"{m}/compose.yaml" for m in missing)
    return f"root compose.yaml does not include {detail} yet (the lead registers includes)"


def missing_frontend(root: Path = REPO_ROOT) -> str | None:
    if (root / "frontend/package.json").is_file():
        return None
    return "needs frontend/package.json (workstream H); the frontend is not on this branch yet"
