"""Module manifest and project-layout rules (AGENTS.md; brief sections 3.2, 3.5 and 3.6)."""

import re
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from agentos_tests.repo import (
    CORE_MODULES,
    KNOWN_MODULES,
    REPO_ROOT,
    EventContract,
    Module,
    module_contract,
    module_schema,
)
from agentos_tests.schemas import validator

HEALTH_PATH = "/health/ready"
SERVICE_PORT = 8000
ALLOWED_COPY_ROOTS = ("packages", "contracts")


def schema_errors(manifest: Any) -> list[str]:
    return [
        f"{'/'.join(str(p) for p in error.absolute_path) or '<root>'}: {error.message}"
        for error in validator(module_schema()).iter_errors(manifest)
    ]


def manifest_problems(
    module: Module, modules: Sequence[Module], events: Mapping[str, EventContract]
) -> list[str]:
    """Rules a single manifest must satisfy beyond its JSON Schema."""
    manifest = module.manifest
    problems: list[str] = []
    if manifest.get("id") != module.id:
        problems.append(f"id {manifest.get('id')!r} must equal the directory name {module.id!r}")
    service = manifest.get("service") or {}
    if service.get("host") != module.id:
        problems.append(f"service.host {service.get('host')!r} must equal the module id")
    if service.get("port") != SERVICE_PORT:
        problems.append(f"service.port must be {SERVICE_PORT}")
    if service.get("health") != HEALTH_PATH:
        problems.append(f"service.health must be {HEALTH_PATH}")

    kind = "core" if module.id in CORE_MODULES else "optional"
    if manifest.get("kind") != kind:
        problems.append(f"kind must be {kind} (brief section 3.6)")
    if kind == "optional":
        if manifest.get("profile") != module.id:
            problems.append(
                f"profile {manifest.get('profile')!r} must equal the module id (brief section 3.6: each optional service has its own profile)"
            )
        if not manifest.get("entitlement"):
            problems.append("optional modules need an entitlement")
    elif manifest.get("entitlement") is not None:
        problems.append("core modules are always licensed; entitlement must be null")

    dependencies = manifest.get("dependencies") or {}
    required = list(dependencies.get("required") or [])
    optional = list(dependencies.get("optional") or [])
    known = set(KNOWN_MODULES) | {other.id for other in modules}
    if module.id in required + optional:
        problems.append("a module cannot depend on itself")
    for dependency in sorted(set(required) & set(optional)):
        problems.append(f"{dependency} is both a required and an optional dependency")
    for dependency in required + optional:
        if dependency not in known:
            problems.append(f"depends on unknown module {dependency}")
    for dependency in required:
        if dependency not in CORE_MODULES:
            problems.append(
                f"required dependency {dependency} is not Core; optional capabilities must degrade"
            )

    entitlement = manifest.get("entitlement")
    for action in manifest.get("actions") or []:
        action_id = str(action.get("id"))
        if not action_id.startswith(f"{module.id}."):
            problems.append(f"action {action_id} must start with '{module.id}.'")
        if action.get("licensed") and not entitlement:
            problems.append(f"action {action_id} is licensed but the module has no entitlement")
        if (
            kind == "optional"
            and action.get("min_role") != "operator"
            and not action.get("licensed")
        ):
            problems.append(f"action {action_id} of an optional module must be licensed")
        if kind == "core" and action.get("licensed"):
            problems.append(f"action {action_id} of a core module cannot be licensed")

    declared = manifest.get("events") or {}
    for ref in declared.get("publishes") or []:
        contract = events.get(ref)
        if contract is None:
            problems.append(f"publishes {ref}, which has no schema in contracts/events")
        elif module.id not in contract.owners():
            problems.append(f"publishes {ref} but its contract names owners {contract.owners()}")
    for ref in declared.get("consumes") or []:
        contract = events.get(ref)
        if contract is None:
            problems.append(f"consumes {ref}, which has no schema in contracts/events")
        elif module.id not in contract.consumers():
            problems.append(f"consumes {ref} but its contract x-consumers omits {module.id}")
    return problems


def _overlaps(a: str, b: str) -> bool:
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def cross_module_problems(modules: Sequence[Module]) -> list[str]:
    """Rules across manifests: routes, UI features and actions are claimed once."""
    problems: list[str] = []
    claimed: list[tuple[str, str]] = []
    features: dict[str, str] = {}
    for module in modules:
        for route in module.manifest.get("routes") or []:
            prefix = str(route.get("prefix"))
            for other_prefix, owner in claimed:
                if owner != module.id and _overlaps(prefix, other_prefix):
                    problems.append(
                        f"{module.id} route {prefix} overlaps {owner} route {other_prefix}"
                    )
            claimed.append((prefix, module.id))
        ui = module.manifest.get("ui")
        if isinstance(ui, dict):
            owner = features.setdefault(str(ui.get("feature")), module.id)
            if owner != module.id:
                problems.append(
                    f"{module.id} ui.feature {ui.get('feature')} already used by {owner}"
                )
    return problems


def unpublished_owned_events(
    modules: Sequence[Module], events: Mapping[str, EventContract]
) -> list[str]:
    """An event contract owner that is on the branch must declare that it publishes the event."""
    present = {module.id: module for module in modules}
    problems: list[str] = []
    for ref, contract in sorted(events.items()):
        for owner in contract.owners():
            module = present.get(owner)
            if module is None:
                continue
            if ref not in ((module.manifest.get("events") or {}).get("publishes") or []):
                problems.append(f"{owner} owns {ref} in contracts/events but does not publish it")
    return problems


def _copy_sources(dockerfile: str) -> list[str]:
    sources: list[str] = []
    for line in dockerfile.splitlines():
        tokens = line.strip().split()
        if not tokens or tokens[0].upper() not in ("COPY", "ADD"):
            continue
        args = [token for token in tokens[1:] if not token.startswith("--")]
        if any(token.startswith("--from") for token in tokens[1:]) or len(args) < 2:
            continue
        sources += args[:-1]
    return sources


def project_file_problems(module: Module, root: Path = REPO_ROOT) -> list[str]:
    """AGENTS.md "Python module layout" and brief section 3.5 "missing project files"."""
    package = module.package
    required = [
        "module.yaml",
        "pyproject.toml",
        "uv.lock",
        ".python-version",
        "Dockerfile",
        "compose.yaml",
        "README.md",
        f"src/{package}/__init__.py",
        f"src/{package}/main.py",
        f"src/{package}/cli.py",
        "tests",
    ]
    if (module.manifest.get("service") or {}).get("database"):
        required += ["alembic.ini", "migrations"]
    problems = [f"missing {name}" for name in required if not (module.path / name).exists()]
    contract = module_contract(module.id, root)
    if not contract.is_file():
        problems.append(f"missing {contract.relative_to(root)}")

    pyproject_path = module.path / "pyproject.toml"
    if pyproject_path.is_file():
        pyproject = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
        project = pyproject.get("project") or {}
        if project.get("name") != f"agentos-{module.id}":
            problems.append(f"pyproject name {project.get('name')!r} must be 'agentos-{module.id}'")
        if not str(project.get("requires-python", "")).startswith(">=3.13"):
            problems.append("pyproject requires-python must be >=3.13")
        script = (project.get("scripts") or {}).get(f"agentos-{module.id}")
        if script != f"{package}.cli:main":
            problems.append(f"pyproject script agentos-{module.id} must be {package}.cli:main")
        sources = ((pyproject.get("tool") or {}).get("uv") or {}).get("sources") or {}
        for name, source in sorted(sources.items()):
            path = source.get("path") if isinstance(source, dict) else None
            if path is not None and not str(path).startswith("../packages/"):
                problems.append(f"uv source {name} points at {path}; only ../packages/* is allowed")
    version_file = module.path / ".python-version"
    if version_file.is_file() and not version_file.read_text().strip().startswith("3.13"):
        problems.append(".python-version must be 3.13")

    dockerfile = module.path / "Dockerfile"
    if dockerfile.is_file():
        text = dockerfile.read_text(encoding="utf-8")
        for source in _copy_sources(text):
            top = source.removeprefix("./").split("/")[0]
            if top not in (*ALLOWED_COPY_ROOTS, module.id):
                problems.append(
                    f"Dockerfile copies {source}; copy only packages/, contracts/ or {module.id}/"
                )
        if not re.search(r"^USER\s+10001(:10001)?\s*$", text, flags=re.MULTILINE):
            problems.append("Dockerfile must run as USER 10001")
    return problems


def catalog_problems(catalog: Mapping[str, Any], modules: Sequence[Module]) -> list[str]:
    """Entries in contracts/modules/catalog.json must match the manifests on the branch."""
    present = {module.id: module.manifest for module in modules}
    problems: list[str] = []
    for entry in catalog.get("modules") or []:
        module_id = entry.get("id")
        if module_id not in present:
            problems.append(f"catalog lists {module_id} but {module_id}/module.yaml does not exist")
        elif entry != present[module_id]:
            problems.append(f"catalog entry for {module_id} differs from {module_id}/module.yaml")
    return problems
