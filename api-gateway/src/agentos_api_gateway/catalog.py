import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentos_auth.principal import MinRole


@dataclass(frozen=True, slots=True)
class ModuleAction:
    id: str
    min_role: MinRole
    licensed: bool = False


@dataclass(frozen=True, slots=True)
class Module:
    id: str
    kind: str
    entitlement: str | None
    upstream: str
    health: str
    actions: tuple[ModuleAction, ...]

    @property
    def gated(self) -> bool:
        """Every action needs the entitlement, so the gateway may check it before forwarding."""
        return bool(self.entitlement and self.actions and all(a.licensed for a in self.actions))


@dataclass(frozen=True, slots=True)
class Route:
    prefix: str
    module: Module
    public: bool


def matches(path: str, prefix: str) -> bool:
    """Segment-aware prefix match: /api/v1/me matches /api/v1/me/x but not /api/v1/meta."""
    return path == prefix or path.startswith(prefix.rstrip("/") + "/")


class Catalog:
    """Routes and modules from contracts/modules/catalog.json, baked into the image at build."""

    def __init__(self, modules: Iterable[Module], routes: Iterable[Route]) -> None:
        self.modules = tuple(sorted(modules, key=lambda module: module.id))
        self._by_id = {module.id: module for module in self.modules}
        self._routes = tuple(sorted(routes, key=lambda route: len(route.prefix), reverse=True))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Catalog":
        modules: list[Module] = []
        routes: list[Route] = []
        for item in data["modules"]:
            service = item["service"]
            module = Module(
                id=item["id"],
                kind=item["kind"],
                entitlement=item.get("entitlement"),
                upstream=f"http://{service['host']}:{service['port']}",
                health=service["health"],
                actions=tuple(
                    ModuleAction(
                        id=action["id"],
                        min_role=action["min_role"],
                        licensed=bool(action.get("licensed", False)),
                    )
                    for action in item.get("actions", [])
                ),
            )
            modules.append(module)
            routes.extend(
                Route(prefix=route["prefix"], module=module, public=bool(route.get("public")))
                for route in item.get("routes", [])
            )
        return cls(modules, routes)

    @classmethod
    def load(cls, path: Path) -> "Catalog":
        return cls.from_dict(json.loads(path.read_text()))

    def module(self, module_id: str) -> Module | None:
        return self._by_id.get(module_id)

    def route(self, path: str) -> Route | None:
        for route in self._routes:
            if matches(path, route.prefix):
                return route
        return None
