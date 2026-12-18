import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class LicensableModule:
    id: str
    name: str
    entitlement: str
    description: str


@dataclass(frozen=True)
class Catalog:
    """Modules that declare an entitlement in contracts/modules/catalog.json (baked at build)."""

    modules: tuple[LicensableModule, ...]
    service_ids: frozenset[str] = frozenset()

    @property
    def entitlements(self) -> tuple[str, ...]:
        return tuple(sorted({module.entitlement for module in self.modules}))

    def name_of(self, entitlement: str) -> str:
        names = [module.name for module in self.modules if module.entitlement == entitlement]
        return " / ".join(names) if names else entitlement

    @classmethod
    def from_document(cls, document: dict[str, object]) -> "Catalog":
        raw_modules = document.get("modules", [])
        if not isinstance(raw_modules, list):
            raise ValueError("catalog modules must be a list")
        modules = [
            LicensableModule(
                id=item["id"],
                name=item["name"],
                entitlement=item["entitlement"],
                description=item["description"],
            )
            for item in raw_modules
            if item.get("entitlement")
        ]
        return cls(
            tuple(sorted(modules, key=lambda module: module.id)),
            frozenset(item["id"] for item in raw_modules),
        )

    @classmethod
    def load(cls, path: Path) -> "Catalog":
        return cls.from_document(json.loads(path.read_text(encoding="utf-8")))
