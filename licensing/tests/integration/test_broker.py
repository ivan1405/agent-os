"""Outbox relay against a real NATS 2.11 server with the module's broker ACL."""

import asyncio
import json
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import httpx
import nats
import pytest
from agentos_messaging import BrokerUser, EventEnvelope, nats_config
from nats.js.api import StreamConfig
from nats.js.errors import NotFoundError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

from agentos_licensing.main import create_app
from tests.conftest import TENANT_A, Tokens, bearer
from tests.integration.conftest import eventually, published_port, settings_for, wait_for_port

pytestmark = pytest.mark.integration
NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")
BROKER_PASSWORD = "licensing-test-broker-password"
ADMIN_PASSWORD = "nats-admin-test-password"


@pytest.fixture
def nats_url(tmp_path: Path) -> Iterator[str]:
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    config = tmp_path / "nats.json"
    config.write_text(
        nats_config(
            [BrokerUser("licensing", BROKER_PASSWORD, publishes=["license.changed.v1"])],
            ADMIN_PASSWORD,
        )
    )
    config.chmod(0o644)
    container = subprocess.check_output(
        ["docker", "run", "-d", "--rm", "-p", "127.0.0.1::4222",
         "-v", f"{config}:/etc/nats/nats.json:ro", NATS_IMAGE, "-c", "/etc/nats/nats.json"],
        text=True,
    ).strip()  # fmt: skip
    try:
        port = published_port(container, "4222/tcp")
        wait_for_port(port)
        yield f"nats://127.0.0.1:{port}"
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


async def test_grant_change_is_published_once_through_the_outbox(
    nats_url: str, database_url: URL, secrets_dir: Path, tokens: Tokens
) -> None:
    admin = await nats.connect(nats_url, user="admin", password=ADMIN_PASSWORD)
    js = admin.jetstream()
    await js.add_stream(StreamConfig(name="EVENTS", subjects=["events.>"], duplicate_window=120))
    app = create_app(settings_for(database_url, secrets_dir, nats_url), http=tokens.http())
    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://l") as api,
        ):
            await eventually(lambda: app.state.jobs.publisher is not None)
            assert (await api.get("/health/ready")).status_code == 200
            created = await api.post(
                "/api/v1/licensing/grants",
                json={"tenant_id": str(TENANT_A), "entitlement": "finops", "reason": "Synthetic"},
                headers={**bearer(tokens.operator()), "X-Correlation-Id": "corr-licensing-1"},
            )
            assert created.status_code == 201

            async def last_event() -> EventEnvelope | None:
                try:
                    message = await js.get_last_msg("EVENTS", "events.license.changed.v1")
                except NotFoundError:
                    return None
                return EventEnvelope.decode(message.data)

            event = None
            for _ in range(100):
                event = await last_event()
                if event is not None:
                    break
                await asyncio.sleep(0.1)
            assert event is not None
            assert (event.producer, event.tenant_id, event.correlation_id) == (
                "licensing",
                TENANT_A,
                "corr-licensing-1",
            )
            assert event.data["grant_id"] == created.json()["id"]
            assert event.data["status"] == "active"
            assert "Synthetic" not in json.dumps(event.data)
            info = await js.stream_info("EVENTS")
            assert info.state.messages == 1
    finally:
        await admin.close()

    engine = create_engine(database_url)
    try:
        with engine.connect() as conn:
            pending = conn.execute(
                text("SELECT count(*) FROM event_outbox WHERE published_at IS NULL")
            ).scalar_one()
        assert pending == 0
    finally:
        engine.dispose()


async def test_readiness_fails_while_the_broker_is_unreachable(
    database_url: URL, secrets_dir: Path, tokens: Tokens
) -> None:
    app = create_app(
        settings_for(database_url, secrets_dir, "nats://127.0.0.1:1"), http=tokens.http()
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://l") as api,
    ):
        response = await api.get("/health/ready")
        assert response.status_code == 503
