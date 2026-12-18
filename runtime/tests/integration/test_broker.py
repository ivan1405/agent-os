"""Outbox relay against a real NATS 2.11 JetStream with the manifest's broker permissions."""

import asyncio
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import nats
import pytest
import yaml
from agentos_messaging import BrokerUser, EventEnvelope, JetStreamBroker, nats_config
from agentos_messaging.outbox import OutboxRelay
from nats.js.api import StreamConfig
from sqlalchemy import select

from agentos_runtime.adapters.tables import outbox
from tests.conftest import TENANT
from tests.fakes import definition
from tests.integration.harness import Harness

pytestmark = pytest.mark.integration
NATS_IMAGE = "nats:2.11-alpine"
MANIFEST = yaml.safe_load((Path(__file__).resolve().parents[2] / "module.yaml").read_text())
USERS = [
    BrokerUser("runtime", "runtime-pw", publishes=MANIFEST["events"]["publishes"]),
    BrokerUser("finops", "finops-pw", consumes=["usage.recorded.v1"]),
]


def _wait_for_port(port: int) -> None:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise TimeoutError("nats did not start")


@pytest.fixture
def nats_url(tmp_path: Path) -> Iterator[str]:
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    config = tmp_path / "nats.json"
    config.write_text(nats_config(USERS, "admin-pw"))
    config.chmod(0o644)
    container = subprocess.check_output(
        [
            "docker", "run", "-d", "--rm", "-p", "127.0.0.1::4222",
            "-v", f"{config}:/etc/nats/nats.json:ro", NATS_IMAGE, "-c", "/etc/nats/nats.json",
        ],
        text=True,
    ).strip()  # fmt: skip
    try:
        mapping = subprocess.check_output(["docker", "port", container, "4222/tcp"], text=True)
        port = int(mapping.splitlines()[0].rsplit(":", 1)[1])
        _wait_for_port(port)
        yield f"nats://127.0.0.1:{port}"
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


async def _create_stream(url: str) -> None:
    admin = await nats.connect(servers=[url], user="admin", password="admin-pw")
    await admin.jetstream().add_stream(
        StreamConfig(name="EVENTS", subjects=["events.>"], duplicate_window=120)
    )
    await admin.close()


async def _published(h: Harness) -> list[bool]:
    async with h.engine.connect() as conn:
        rows = await conn.execute(select(outbox.c.published_at).order_by(outbox.c.created_at))
        return [row.published_at is not None for row in rows]


async def test_outbox_relay_publishes_usage_and_completion_once(
    harness: Harness, nats_url: str
) -> None:
    h = harness
    await _create_stream(nats_url)
    h.registry.publish(TENANT, definition())
    run_id = (await h.start(1)).json()["id"]
    await h.drain()
    assert await _published(h) == [False, False]

    runtime = await JetStreamBroker.connect(
        nats_url, service_id="runtime", user="runtime", password="runtime-pw"
    )
    finops = await JetStreamBroker.connect(
        nats_url, service_id="finops", user="finops", password="finops-pw"
    )
    try:
        relay = OutboxRelay(h.engine, outbox, runtime)
        assert await relay.publish_pending() == 2
        assert await relay.publish_pending() == 0
        assert await _published(h) == [True, True]

        received: list[EventEnvelope] = []
        stop = asyncio.Event()

        async def handle(envelope: EventEnvelope) -> None:
            received.append(envelope)
            stop.set()

        await asyncio.wait_for(finops.consume("usage.recorded.v1", handle, stop=stop), 15)
        (usage,) = received
        data: dict[str, Any] = usage.model_dump(mode="json")["data"]
        assert (usage.type, usage.producer, str(usage.tenant_id)) == (
            "usage.recorded",
            "runtime",
            str(TENANT),
        )
        assert (data["usage_id"], data["pricing"]["estimated_cost"]) == (
            f"native:{run_id}:step_1",
            "0.004000",
        )

        # A relay that crashed after publishing but before marking re-sends; the broker drops it.
        assert await runtime.publish(usage) is False
        foreign = EventEnvelope.model_validate(
            {**usage.model_dump(mode="json"), "type": "session.imported"}
        )
        with pytest.raises(Exception):  # noqa: B017 - permission violation surfaces as a timeout
            await runtime.publish(foreign)
    finally:
        await runtime.close()
        await finops.close()
