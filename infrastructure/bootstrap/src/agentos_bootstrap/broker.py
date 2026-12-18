import asyncio
import json
import time

import nats
from agentos_messaging import STREAM
from nats.aio.client import Client
from nats.js.api import DiscardPolicy, RetentionPolicy, StorageType, StreamConfig
from nats.js.errors import NotFoundError

DAY_SECONDS = 86_400


def stream_config(*, max_age_days: int, max_bytes: int) -> StreamConfig:
    return StreamConfig(
        name=STREAM,
        subjects=["events.>"],
        retention=RetentionPolicy.LIMITS,
        storage=StorageType.FILE,
        discard=DiscardPolicy.OLD,
        max_age=max_age_days * DAY_SECONDS,
        max_bytes=max_bytes,
        max_msg_size=1024 * 1024,
        duplicate_window=120,
        num_replicas=1,
    )


async def _connect(url: str, user: str, password: str, timeout_seconds: float) -> Client:
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            return await nats.connect(
                url, user=user, password=password, connect_timeout=5, allow_reconnect=False
            )
        except Exception:
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(1)


async def reload_config(url: str, system_password: str, *, timeout_seconds: float = 60.0) -> str:
    """Make the running server re-read its configuration file. Returns the server id."""
    connection = await _connect(url, "system", system_password, timeout_seconds)
    try:
        ping = await connection.request("$SYS.REQ.SERVER.PING", b"", timeout=5)
        server_id = json.loads(ping.data)["server"]["id"]
        reply = await connection.request(f"$SYS.REQ.SERVER.{server_id}.RELOAD", b"", timeout=10)
        error = json.loads(reply.data).get("error")
        if error:
            raise RuntimeError(f"nats reload failed: {error.get('description', error)}")
        return str(server_id)
    finally:
        await connection.close()


async def provision_stream(
    url: str,
    admin_password: str,
    *,
    max_age_days: int = 30,
    max_bytes: int = 1024**3,
    timeout_seconds: float = 60.0,
) -> str:
    """Create or update the EVENTS stream. Returns 'created' or 'updated'."""
    connection = await _connect(url, "admin", admin_password, timeout_seconds)
    try:
        js = connection.jetstream()
        config = stream_config(max_age_days=max_age_days, max_bytes=max_bytes)
        try:
            await js.stream_info(STREAM)
        except NotFoundError:
            await js.add_stream(config)
            return "created"
        await js.update_stream(config)
        return "updated"
    finally:
        await connection.close()
