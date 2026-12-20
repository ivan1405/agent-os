import copy
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

from agentos_ingestion.application.ports import Discovery
from agentos_ingestion.config import Limits
from agentos_ingestion.connectors.filesystem import discover
from agentos_ingestion.connectors.jsonl import JsonlLines


class JsonlConnector:
    """Shared discovery, reading and checkpointing for JSONL transcript formats."""

    def matches(self, relative: PurePosixPath) -> bool:
        raise NotImplementedError

    def discover(self, root: Path, limits: Limits) -> Discovery:
        return discover(
            root,
            self.matches,
            max_files=limits.max_files_per_source,
            max_depth=limits.max_depth,
        )

    def read(
        self, handle: BinaryIO, offset: int, line_no: int, stop: int, limits: Limits
    ) -> JsonlLines:
        return JsonlLines(handle, offset, line_no, stop, limits.max_record_bytes)

    def checkpoint(self, state: dict[str, Any]) -> dict[str, Any]:
        # Never persist raw filesystem paths (e.g. `project` / cwd) into source_files.parser_state.
        return copy.deepcopy({key: value for key, value in state.items() if key != "project"})
