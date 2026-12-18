import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Module:
    id: str
    database: bool
    publishes: tuple[str, ...]
    consumes: tuple[str, ...]

    @property
    def database_name(self) -> str:
        return self.id.replace("-", "_")


def parse_catalog(document: dict[str, Any]) -> list[Module]:
    return [
        Module(
            id=manifest["id"],
            database=bool(manifest["service"]["database"]),
            publishes=tuple(manifest["events"]["publishes"]),
            consumes=tuple(manifest["events"]["consumes"]),
        )
        for manifest in document["modules"]
    ]


def load_catalog(path: Path) -> list[Module]:
    return parse_catalog(json.loads(path.read_text()))
