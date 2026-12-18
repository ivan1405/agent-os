"""Line-oriented reading with byte offsets, record size limits and pending final lines."""

from collections.abc import Iterator
from typing import BinaryIO

from agentos_ingestion.application.ports import RawLine

CHUNK_BYTES = 1024 * 1024


class JsonlLines:
    """Yields complete lines between `offset` and `stop`.

    Lines longer than `max_record_bytes` are yielded with `data=None` and their bytes are
    discarded while scanning, so memory stays bounded. Bytes after the last newline are left
    for the next read: `end_offset` stops at the last complete line and `pending_bytes`
    counts the unfinished remainder.
    """

    def __init__(
        self,
        handle: BinaryIO,
        offset: int,
        line_no: int,
        stop: int,
        max_record_bytes: int,
        chunk_bytes: int = CHUNK_BYTES,
    ) -> None:
        self._handle = handle
        self._start = offset
        self._stop = stop
        self._max = max_record_bytes
        self._chunk = chunk_bytes
        self.end_offset = offset
        self.line_no = line_no
        self.pending_bytes = 0

    def __iter__(self) -> Iterator[RawLine]:
        self._handle.seek(self._start)
        position = self._start
        line_start = self._start
        buffer = bytearray()
        discarding = False
        discarded = 0
        while position < self._stop:
            chunk = self._handle.read(min(self._chunk, self._stop - position))
            if not chunk:
                break
            cursor = 0
            while cursor < len(chunk):
                newline = chunk.find(b"\n", cursor)
                piece = chunk[cursor:] if newline < 0 else chunk[cursor:newline]
                if discarding:
                    discarded += len(piece)
                else:
                    buffer += piece
                    if len(buffer) > self._max:
                        discarding, discarded = True, len(buffer)
                        buffer.clear()
                if newline < 0:
                    break
                self.line_no += 1
                size = discarded if discarding else len(buffer)
                data = None if discarding else bytes(buffer)
                yield RawLine(line_start, self.line_no, size, data)
                line_start = position + newline + 1
                self.end_offset = line_start
                buffer.clear()
                discarding, discarded = False, 0
                cursor = newline + 1
            position += len(chunk)
        self.pending_bytes = position - line_start
