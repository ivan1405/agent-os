import asyncio
import time

import nats
from agentos_messaging import STREAM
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


async def provision_stream(
    url: str,
    admin_password: str,
    *,
    max_age_days: int = 30,
    max_bytes: int = 1024**3,
    timeout_seconds: float = 60.0,
) -> str:
    """Create or update the EVENTS stream. Returns 'created' or 'updated'."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        try:
            connection = await nats.connect(
                url, user="admin", password=admin_password, connect_timeout=5, allow_reconnect=False
            )
            break
        except Exception:
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(1)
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
