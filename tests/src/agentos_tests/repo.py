"""Read-only views of the repository: modules, manifests and contracts."""

import json
import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(os.environ.get("AGENTOS_REPO_ROOT") or Path(__file__).resolve().parents[3])
TESTS_ROOT = REPO_ROOT / "tests"

# Brief section 3.6: Core is the gateway, identity, licensing and registry; everything else is
# an optional profile.
CORE_MODULES: tuple[str, ...] = ("api-gateway", "identity", "licensing", "registry")
OPTIONAL_MODULES: tuple[str, ...] = (
    "marketplace",
    "studio",
    "runtime",
    "model-gateway",
    "distribution",
    "ingestion",
    "observability",
    "finops",
    "evaluations",
    "governance",
)
KNOWN_MODULES: tuple[str, ...] = CORE_MODULES + OPTIONAL_MODULES
# AGENTS.md "Docker and Compose": services the lead's infrastructure/compose.yaml declares.
INFRASTRUCTURE_SERVICES: tuple[str, ...] = (
    "secrets-init",
    "postgres",
    "postgres-provision",
    "nats",
    "nats-provision",
)


@dataclass(frozen=True)
class Module:
    id: str
    path: Path
    manifest: dict[str, Any]

    @property
    def package(self) -> str:
        return "agentos_" + self.id.replace("-", "_")

    @property
    def database(self) -> str:
        return self.id.replace("-", "_")

    @property
    def optional(self) -> bool:
        return self.manifest.get("kind") == "optional"

    @property
    def profile(self) -> str | None:
        profile = self.manifest.get("profile")
        return str(profile) if profile else None


def module_ids(root: Path = REPO_ROOT) -> list[str]:
    return sorted(path.parent.name for path in root.glob("*/module.yaml"))


def module_present(module_id: str, root: Path = REPO_ROOT) -> bool:
    return (root / module_id / "module.yaml").is_file()


def load_modules(root: Path = REPO_ROOT) -> list[Module]:
    modules = []
    for module_id in module_ids(root):
        path = root / module_id
        manifest = yaml.safe_load((path / "module.yaml").read_text(encoding="utf-8"))
        modules.append(Module(module_id, path, manifest if isinstance(manifest, dict) else {}))
    return modules


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@cache
def module_schema() -> dict[str, Any]:
    schema: dict[str, Any] = read_json(REPO_ROOT / "contracts/modules/module.schema.json")
    return schema


@dataclass(frozen=True)
class EventContract:
    type: str
    major: int
    directory: Path

    @property
    def ref(self) -> str:
        return f"{self.type}.v{self.major}"

    @property
    def schema_path(self) -> Path:
        return self.directory / "schema.json"

    @property
    def examples(self) -> list[Path]:
        return sorted((self.directory / "examples").glob("*.json"))

    def schema(self) -> dict[str, Any]:
        schema: dict[str, Any] = read_json(self.schema_path)
        return schema

    def owners(self) -> list[str]:
        owner = self.schema().get("x-owner", [])
        return [owner] if isinstance(owner, str) else list(owner)

    def consumers(self) -> list[str]:
        return list(self.schema().get("x-consumers", []))


def event_contracts(root: Path = REPO_ROOT) -> list[EventContract]:
    contracts = []
    for schema in sorted(root.glob("contracts/events/*/v*/schema.json")):
        event_type = schema.parent.parent.name
        if event_type == "envelope":
            continue
        contracts.append(EventContract(event_type, int(schema.parent.name[1:]), schema.parent))
    return contracts


def openapi_contracts(root: Path = REPO_ROOT) -> list[Path]:
    return sorted(root.glob("contracts/http/*/v*/openapi.yaml"))


def module_contract(module_id: str, root: Path = REPO_ROOT) -> Path:
    return root / "contracts/http" / module_id / "v1/openapi.yaml"


def root_compose_file(root: Path = REPO_ROOT) -> Path:
    return root / "compose.yaml"


@cache
def dev_accounts() -> dict[str, Any]:
    accounts: dict[str, Any] = read_json(REPO_ROOT / "contracts/auth/dev-accounts.json")
    return accounts
