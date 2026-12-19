"""Import use case: discover, read, normalize and persist one source, file by file."""

import json
import logging
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_ingestion.adapters import store
from agentos_ingestion.adapters.tables import source_files, sources
from agentos_ingestion.application.ports import Connector, Discovered, LineContext, RawLine
from agentos_ingestion.config import Limits, RootConfig
from agentos_ingestion.connectors.claude_code import ClaudeCodeConnector
from agentos_ingestion.connectors.codex import CodexConnector
from agentos_ingestion.connectors.copilot import CopilotConnector
from agentos_ingestion.connectors.filesystem import (
    RootUnavailableError,
    UnsafeRootError,
    check_root,
    digest,
    head,
    open_verified,
)
from agentos_ingestion.domain import identity
from agentos_ingestion.domain.checkpoints import (
    HEAD_BYTES,
    Checkpoint,
    Fingerprint,
    ReadPlan,
    plan_read,
)
from agentos_ingestion.domain.diagnostics import ErrorCode, QuarantineError

_log = logging.getLogger("agentos.ingestion.importer")
Progress = Callable[[UUID, UUID], Awaitable[None]]


def default_connectors() -> dict[str, Connector]:
    return {
        "claude_code": ClaudeCodeConnector(),
        "codex": CodexConnector(),
        "copilot": CopilotConnector(),
    }


@dataclass(slots=True)
class RunReport:
    counts: store.Counts = field(default_factory=store.Counts)
    files_seen: int = 0
    files_read: int = 0
    files_skipped: int = 0
    files_rotated: int = 0
    usage_recorded: int = 0
    pending_bytes: int = 0
    error_code: ErrorCode | None = None
    error_files: int = 0
    fatal: bool = False

    def file_error(self, code: ErrorCode) -> None:
        self.files_skipped += 1
        if self.error_code in (None, code):
            self.error_code = code
            self.error_files += 1

    @property
    def status(self) -> str:
        if self.fatal:
            return "failed"
        return "partial" if self.error_code else "succeeded"


@dataclass(frozen=True, slots=True)
class KnownFile:
    pk: UUID
    checkpoint: Checkpoint
    open_usage: list[str]
    status: str


class Importer:
    def __init__(
        self,
        engine: AsyncEngine,
        roots: Mapping[str, RootConfig],
        limits: Limits,
        *,
        connectors: Mapping[str, Connector] | None = None,
        clock: Callable[[], float] = time.time,
        home: str | None = None,
    ) -> None:
        self._engine = engine
        self._roots = roots
        self._limits = limits
        self._connectors = dict(connectors or default_connectors())
        self._clock = clock
        self._home = home

    async def run(
        self,
        tenant_id: UUID,
        source_id: UUID,
        run_id: UUID,
        mode: str,
        *,
        progress: Progress | None = None,
    ) -> RunReport:
        report = RunReport()
        async with self._engine.connect() as conn:
            row = (
                await conn.execute(
                    select(sources).where(
                        sources.c.tenant_id == tenant_id, sources.c.id == source_id
                    )
                )
            ).first()
            known = await self._known_files(conn, tenant_id, source_id)
        if row is None or row.kind not in self._connectors:
            report.fatal, report.error_code = True, "root_not_authorized"
            return report
        root = self._roots.get(row.root or "")
        if root is None or not root.authorizes(tenant_id) or root.kind != row.kind:
            report.fatal, report.error_code = True, "root_not_authorized"
            return report
        try:
            real_root = check_root(root.path, self._home)
        except UnsafeRootError:
            report.fatal, report.error_code = True, "root_not_authorized"
            return report
        except RootUnavailableError:
            report.fatal, report.error_code = True, "root_unavailable"
            return report
        source = store.SourceRef(row.id, tenant_id, row.kind, root.fixtures)
        connector = self._connectors[row.kind]
        discovery = connector.discover(real_root, self._limits)
        report.files_seen = len(discovery.files)
        if discovery.links_outside_root:
            report.error_code = "link_outside_root"
            report.error_files = discovery.links_outside_root
        if discovery.too_many_files:
            report.error_code = "too_many_files"
        for discovered in discovery.files:
            try:
                await self._file(source, connector, discovered, known, mode, run_id, report)
            except Exception as exc:
                _log.warning(
                    "file import failed",
                    extra={
                        "fields": {"source_id": str(source_id), "error_type": type(exc).__name__}
                    },
                )
                report.file_error("file_unreadable")
            if progress is not None:
                await progress(tenant_id, run_id)
        async with self._engine.begin() as conn:
            await store.flush_sessions(conn, tenant_id, correlation_id=str(run_id))
        return report

    async def _known_files(
        self, conn: Any, tenant_id: UUID, source_id: UUID
    ) -> dict[str, KnownFile]:
        result = await conn.execute(
            select(source_files).where(
                source_files.c.tenant_id == tenant_id, source_files.c.source_id == source_id
            )
        )
        return {
            row.relative_path: KnownFile(
                row.id,
                Checkpoint(
                    row.generation,
                    row.byte_offset,
                    row.line_no,
                    row.size,
                    row.mtime_ns,
                    row.inode,
                    row.device,
                    row.head_digest,
                    row.head_len,
                    dict(row.parser_state),
                ),
                list(row.open_usage),
                row.status,
            )
            for row in result
        }

    async def _file(
        self,
        source: store.SourceRef,
        connector: Connector,
        discovered: Discovered,
        known: dict[str, KnownFile],
        mode: str,
        run_id: UUID,
        report: RunReport,
    ) -> None:
        relative = str(discovered.relative)
        existing = known.get(relative)
        file_pk = existing.pk if existing else uuid4()
        file_id = identity.file_id(source.id, relative)
        if discovered.size > self._limits.max_file_bytes:
            report.file_error("file_too_large")
            if existing:
                async with self._engine.begin() as conn:
                    await store.mark_file(conn, source.tenant_id, file_pk, "too_large")
            return
        try:
            handle = open_verified(discovered)
        except OSError:
            report.file_error("file_unreadable")
            return
        with handle:
            head_bytes = head(handle, min(discovered.size, HEAD_BYTES))
            previous = existing.checkpoint if existing else None
            previous_head = None
            if previous is not None and len(head_bytes) >= previous.head_len:
                previous_head = digest(head_bytes[: previous.head_len])
            fingerprint = Fingerprint(
                discovered.size, discovered.mtime_ns, discovered.inode, discovered.device
            )
            plan = plan_read(previous, fingerprint, previous_head)
            if mode == "rescan" and not plan.new_generation:
                plan = ReadPlan("resume", plan.generation, 0, 0, {})
            if plan.new_generation:
                report.files_rotated += 1
            quiescent = self._clock() - discovered.mtime_ns / 1e9 >= self._limits.settle_seconds
            open_usage = list(existing.open_usage) if existing else []

            def position(
                offset: int, line_no: int, size: int, state: dict[str, Any], pending: int
            ) -> store.FilePosition:
                return store.FilePosition(
                    file_pk,
                    file_id,
                    relative,
                    Checkpoint(
                        plan.generation,
                        offset,
                        line_no,
                        size,
                        discovered.mtime_ns,
                        discovered.inode,
                        discovered.device,
                        digest(head_bytes),
                        len(head_bytes),
                        connector.checkpoint(state),
                    ),
                    pending,
                )

            if not plan.reads:
                if existing:
                    pending = existing.checkpoint.size - existing.checkpoint.offset
                    report.pending_bytes += max(pending, 0)
                if open_usage and quiescent and existing:
                    async with self._engine.begin() as conn:
                        await store.settle(
                            conn, source.tenant_id, open_usage, correlation_id=str(run_id)
                        )
                        await store.save_checkpoint(
                            conn,
                            source,
                            position(
                                existing.checkpoint.offset,
                                existing.checkpoint.line_no,
                                existing.checkpoint.size,
                                existing.checkpoint.state,
                                max(existing.checkpoint.size - existing.checkpoint.offset, 0),
                            ),
                            [],
                        )
                return

            report.files_read += 1
            state = dict(plan.state)
            lines = connector.read(handle, plan.offset, plan.line_no, discovered.size, self._limits)
            items: list[store.LineItem] = []
            for raw in lines:
                items.append(self._item(connector, raw, state, discovered, file_id))
                if len(items) >= self._limits.lines_per_transaction:
                    # Intermediate checkpoints keep size -1 so a restart always resumes reading.
                    open_usage = await self._commit(
                        source,
                        items,
                        position(raw.end, raw.line_no, -1, state, 0),
                        open_usage,
                        False,
                        run_id,
                        report,
                    )
                    items = []
            report.pending_bytes += lines.pending_bytes
            await self._commit(
                source,
                items,
                position(
                    lines.end_offset, lines.line_no, discovered.size, state, lines.pending_bytes
                ),
                open_usage,
                quiescent,
                run_id,
                report,
            )

    def _item(
        self,
        connector: Connector,
        raw: RawLine,
        state: dict[str, Any],
        discovered: Discovered,
        file_id: str,
    ) -> store.LineItem:
        kind = connector.kind
        if raw.data is None:
            placeholder = identity.line_digest(f"oversize:{raw.offset}:{raw.size}".encode())
            return store.LineItem(
                kind, raw.line_no, raw.offset, raw.size, placeholder, quarantine="record_too_large"
            )
        line_digest = identity.line_digest(raw.data)
        item = store.LineItem(kind, raw.line_no, raw.offset, raw.size, line_digest)
        stripped = raw.data.strip()
        if not stripped:
            return item
        try:
            text = stripped.decode("utf-8")
        except UnicodeDecodeError:
            item.quarantine = "invalid_encoding"
            return item
        try:
            obj = json.loads(text)
        except (ValueError, RecursionError):
            item.quarantine = "invalid_json"
            return item
        if not isinstance(obj, dict):
            item.quarantine = "not_an_object"
            return item
        context = LineContext(discovered.relative, file_id, line_digest)
        try:
            item.result = connector.normalize(obj, state, context)
        except QuarantineError as exc:
            item.quarantine = exc.code
        except (TypeError, ValueError, KeyError, AttributeError):
            item.quarantine = "unsupported_shape"
        return item

    async def _commit(
        self,
        source: store.SourceRef,
        items: list[store.LineItem],
        file: store.FilePosition,
        open_usage: list[str],
        settle_all: bool,
        run_id: UUID,
        report: RunReport,
    ) -> list[str]:
        async with self._engine.begin() as conn:
            outcome = await store.persist_chunk(
                conn,
                source,
                items,
                run_id=run_id,
                file=file,
                open_usage=open_usage,
                settle_all=settle_all,
            )
        report.counts.add(outcome.counts)
        report.usage_recorded += outcome.usage_recorded
        return outcome.open_usage
