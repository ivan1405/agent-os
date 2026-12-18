"""File generations and resume decisions. Pure: callers supply the observed fingerprint."""

from dataclasses import dataclass, field
from typing import Any, Literal

HEAD_BYTES = 4096

ReadDecision = Literal["new", "resume", "unchanged", "rotated", "truncated"]


@dataclass(frozen=True, slots=True)
class Fingerprint:
    """What the importer observed about a file right before reading it."""

    size: int
    mtime_ns: int
    inode: int
    device: int


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Resume point for one file: generation, byte offset after the last complete line, and
    the connector's parser state at that offset."""

    generation: int
    offset: int
    line_no: int
    size: int
    mtime_ns: int
    inode: int
    device: int
    head_digest: str
    head_len: int
    state: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ReadPlan:
    decision: ReadDecision
    generation: int
    offset: int
    line_no: int
    state: dict[str, Any]

    @property
    def reads(self) -> bool:
        return self.decision != "unchanged"

    @property
    def new_generation(self) -> bool:
        return self.decision in ("rotated", "truncated")


def plan_read(
    checkpoint: Checkpoint | None, observed: Fingerprint, head_digest_now: str | None
) -> ReadPlan:
    """Decide where to read from.

    `head_digest_now` is the digest of the file's first `checkpoint.head_len` bytes now (None
    if the file is shorter than that). A different inode, a shorter file or a changed head
    means the path holds a new generation, which is read from the start.
    """
    if checkpoint is None:
        return ReadPlan("new", 1, 0, 0, {})
    if (observed.inode, observed.device) != (checkpoint.inode, checkpoint.device):
        return ReadPlan("rotated", checkpoint.generation + 1, 0, 0, {})
    if observed.size < checkpoint.offset:
        return ReadPlan("truncated", checkpoint.generation + 1, 0, 0, {})
    if head_digest_now is None or head_digest_now != checkpoint.head_digest:
        return ReadPlan("rotated", checkpoint.generation + 1, 0, 0, {})
    if observed.size == checkpoint.size and observed.mtime_ns == checkpoint.mtime_ns:
        return ReadPlan(
            "unchanged",
            checkpoint.generation,
            checkpoint.offset,
            checkpoint.line_no,
            checkpoint.state,
        )
    return ReadPlan(
        "resume", checkpoint.generation, checkpoint.offset, checkpoint.line_no, checkpoint.state
    )
