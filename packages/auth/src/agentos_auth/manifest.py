from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from agentos_auth.principal import MinRole


@dataclass(frozen=True, slots=True)
class Action:
    id: str
    min_role: MinRole
    licensed: bool


@dataclass(frozen=True, slots=True)
class ModuleManifest:
    """The parts of module.yaml a service needs at runtime to enforce its own actions."""

    id: str
    kind: str
    entitlement: str | None
    actions: dict[str, Action]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ModuleManifest":
        actions = {
            item["id"]: Action(
                id=item["id"], min_role=item["min_role"], licensed=bool(item.get("licensed", False))
            )
            for item in data.get("actions", [])
        }
        manifest = cls(
            id=data["id"], kind=data["kind"], entitlement=data.get("entitlement"), actions=actions
        )
        if any(action.licensed for action in actions.values()) and not manifest.entitlement:
            raise ValueError(f"module {manifest.id} has licensed actions but no entitlement")
        return manifest

    @classmethod
    def load(cls, path: str | Path) -> "ModuleManifest":
        with Path(path).open(encoding="utf-8") as handle:
            return cls.from_dict(yaml.safe_load(handle))

    def action(self, action_id: str) -> Action:
        try:
            return self.actions[action_id]
        except KeyError:
            raise KeyError(f"action {action_id} is not declared in {self.id}/module.yaml") from None
