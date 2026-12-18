"""Connector port: discover, read, normalize and checkpoint one provider's files."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Protocol
from uuid import UUID

from agentos_ingestion.config import Limits
from agentos_ingestion.domain.records import LineResult, ToolKind


@dataclass(frozen=True, slots=True)
class LineContext:
    """Where a line came from. `relative` never leaves the connector or the checkpoint table."""

    relative: PurePosixPath
    file_id: str
    digest: str


@dataclass(frozen=True, slots=True)
class RawLine:
    offset: int
    line_no: int
    size: int
    data: bytes | None  # None: longer than the record size limit, content discarded

    @property
    def end(self) -> int:
        return self.offset + self.size + 1


class LineSource(Protocol):
    """Complete lines from a byte offset; `end_offset`/`pending_bytes` are final after iteration."""

    end_offset: int
    line_no: int
    pending_bytes: int

    def __iter__(self) -> Iterator[RawLine]: ...


@dataclass(frozen=True, slots=True)
class Discovered:
    relative: PurePosixPath
    real_path: Path
    size: int
    mtime_ns: int
    inode: int
    device: int


@dataclass(frozen=True, slots=True)
class Discovery:
    files: list[Discovered]
    links_outside_root: int
    too_many_files: bool


class Connector(Protocol):
    kind: ToolKind

    def discover(self, root: Path, limits: Limits) -> Discovery:
        """List candidate files under an already validated root. Never follows links out."""
        ...

    def read(
        self, handle: BinaryIO, offset: int, line_no: int, stop: int, limits: Limits
    ) -> LineSource:
        """Complete lines between `offset` and `stop`; an unfinished final line stays pending."""
        ...

    def normalize(self, obj: dict[str, Any], state: dict[str, Any], ctx: LineContext) -> LineResult:
        """Turn one parsed row into metadata-only records. Mutates `state`; raises
        QuarantineError for rows that must be quarantined."""
        ...

    def checkpoint(self, state: dict[str, Any]) -> dict[str, Any]:
        """JSON-serializable parser state to persist with the file offset."""
        ...


def session_fallback(kind: str, source_id: UUID, ctx: LineContext) -> str:
    return f"{kind}:{source_id.hex[:8]}:{ctx.file_id}"
