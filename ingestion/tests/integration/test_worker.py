"""Worker: license re-check, polling and outbox relay to a real JetStream."""

import dataclasses

import pytest
from agentos_messaging import JetStreamBroker
from agentos_messaging.outbox import OutboxRelay
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_ingestion.adapters import queries
from agentos_ingestion.adapters.tables import event_outbox
from agentos_ingestion.config import Limits, RootConfig, load_settings
from agentos_ingestion.workers.worker import Worker

from .conftest import BROKER_PASSWORD, create_stream, stream_subjects
from .support import MODULE, NORTHWIND, Platform, make_worker, queue, scalar

pytestmark = pytest.mark.integration
ROOTS = {
    r.name: r
    for r in load_settings(
        {
            "AGENTOS_INGESTION_FIXTURES_DIR": str(MODULE / "fixtures"),
            "AGENTOS_INGESTION_FIXTURES": "on",
        }
    ).roots
}


async def _source(engine: AsyncEngine, root: str, kind: str, poll: int | None = None) -> str:
    async with engine.begin() as conn:
        row = await queries.create_source(
            conn, NORTHWIND, name=root, kind=kind, root=root, simulated=True, enabled=True,
            poll_interval_seconds=poll, created_by="test",
        )  # fmt: skip
    return str(row.id)


@pytest.mark.parametrize(
    ("status", "down", "code"),
    [("expired", False, "not_licensed"), ("active", True, "licensing_unavailable")],
)
async def test_worker_rechecks_the_license_before_reading(
    engine: AsyncEngine, status: str, down: bool, code: str
) -> None:
    platform = Platform()
    platform.entitlements[NORTHWIND] = status
    platform.licensing_down = down
    http = platform.http()
    auth = platform.auth(http)
    assert auth.entitlements is not None
    worker = make_worker(engine, ROOTS, entitlements=auth.entitlements)
    source = await _source(engine, "fixtures-codex", "codex")
    run_id = await queue(engine, NORTHWIND, __import__("uuid").UUID(source))
    assert await worker.run_once() == run_id
    async with engine.connect() as conn:
        run = queries.run_view(await queries.get_run(conn, NORTHWIND, run_id))
    assert (run["status"], run["error"]["code"]) == ("failed", code)
    assert await scalar(engine, "SELECT count(*) FROM usage_records") == 0
    await http.aclose()


async def test_polling_sources_are_queued_and_imported(engine: AsyncEngine) -> None:
    worker: Worker = make_worker(engine, ROOTS)
    await _source(engine, "fixtures-codex", "codex", poll=60)
    assert await worker.run_once() is not None
    assert await scalar(engine, "SELECT mode FROM import_runs") == "poll"
    assert await worker.run_once() is None
    assert await scalar(engine, "SELECT count(*) FROM usage_records") == 3


async def test_outbox_relay_publishes_each_event_once_to_jetstream(
    engine: AsyncEngine, nats_url: str
) -> None:
    await create_stream(nats_url)
    worker = make_worker(engine, ROOTS, Limits(settle_seconds=0))
    for root, kind in (("fixtures-claude-code", "claude_code"), ("fixtures-codex", "codex")):
        source = __import__("uuid").UUID(await _source(engine, root, kind))
        await queue(engine, NORTHWIND, source)
        await worker.run_once()
    broker = await JetStreamBroker.connect(
        nats_url, service_id="ingestion", user="ingestion", password=BROKER_PASSWORD
    )
    relay = OutboxRelay(engine, event_outbox, broker)
    assert await relay.publish_pending() == 10
    assert await stream_subjects(nats_url) == {
        "events.usage.recorded.v1": 7,
        "events.session.imported.v1": 3,
    }
    async with engine.begin() as conn:
        await conn.exec_driver_sql("UPDATE event_outbox SET published_at = NULL")
    await relay.publish_pending()
    assert await stream_subjects(nats_url) == {
        "events.usage.recorded.v1": 7,
        "events.session.imported.v1": 3,
    }
    await broker.close()


REAL_CLAUDE = RootConfig(
    "claude-code", "claude_code", MODULE / "fixtures" / "claude_code", frozenset({NORTHWIND})
)


async def test_an_approved_root_gets_a_polling_source_that_imports_without_setup(
    engine: AsyncEngine,
) -> None:
    assert (
        await make_worker(
            engine, {REAL_CLAUDE.name: REAL_CLAUDE}, sources_for=(REAL_CLAUDE,)
        ).run_once()
        is not None
    )

    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT tenant_id, name, kind, root, simulated, enabled,"
                    " poll_interval_seconds, created_by FROM sources"
                )
            )
        ).all()
    assert [tuple(row) for row in rows] == [
        (
            NORTHWIND,
            "claude-code",
            "claude_code",
            "claude-code",
            False,
            True,
            60,
            "system:ingestion",
        )
    ]
    assert await scalar(engine, "SELECT mode || ':' || status FROM import_runs") == "poll:succeeded"
    assert await scalar(engine, "SELECT count(*) FROM sessions") == 2

    restarted = make_worker(engine, {REAL_CLAUDE.name: REAL_CLAUDE}, sources_for=(REAL_CLAUDE,))
    assert await restarted.run_once() is None
    assert await scalar(engine, "SELECT count(*) FROM sources") == 1


async def test_a_tenant_already_reading_the_root_gets_no_second_source(
    engine: AsyncEngine,
) -> None:
    async with engine.begin() as conn:
        await queries.create_source(
            conn, NORTHWIND, name="My Claude Code", kind="claude_code", root="claude-code",
            simulated=False, enabled=True, poll_interval_seconds=None, created_by="test",
        )  # fmt: skip

    assert (
        await make_worker(
            engine, {REAL_CLAUDE.name: REAL_CLAUDE}, sources_for=(REAL_CLAUDE,)
        ).run_once()
        is None
    )

    assert await scalar(engine, "SELECT string_agg(name, ',') FROM sources") == "My Claude Code"


async def test_root_sources_are_imported_for_the_root_owner(engine: AsyncEngine) -> None:
    owner = "a1000000-0000-4000-8000-000000000001"
    async with engine.begin() as conn:
        await queries.create_source(
            conn, NORTHWIND, name="Before owners", kind="claude_code", root="claude-code",
            simulated=False, enabled=True, poll_interval_seconds=60, created_by="system:ingestion",
        )  # fmt: skip
    owned = dataclasses.replace(REAL_CLAUDE, owner=owner)
    await make_worker(engine, {owned.name: owned}, sources_for=(owned,)).run_once()

    assert await scalar(engine, "SELECT string_agg(imported_by, ',') FROM sources") == owner
