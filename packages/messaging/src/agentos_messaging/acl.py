import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from agentos_messaging.envelope import STREAM, durable_name, subject_for


def inbox_prefix(service_id: str) -> str:
    return f"_INBOX_{service_id.replace('-', '_')}"


def broker_permissions(
    service_id: str, publishes: Iterable[str], consumes: Iterable[str]
) -> dict[str, Any]:
    """NATS permissions that let a module publish only its own events and read only its consumers."""
    allow_publish = [subject_for(ref) for ref in sorted(set(publishes))]
    allow_publish += ["$JS.API.INFO", f"$JS.API.STREAM.INFO.{STREAM}"]
    for ref in sorted(set(consumes)):
        durable = durable_name(service_id, ref)
        allow_publish += [
            f"$JS.API.CONSUMER.CREATE.{STREAM}.{durable}.{subject_for(ref)}",
            f"$JS.API.CONSUMER.INFO.{STREAM}.{durable}",
            f"$JS.API.CONSUMER.MSG.NEXT.{STREAM}.{durable}",
            f"$JS.ACK.{STREAM}.{durable}.>",
        ]
    return {
        "publish": {"allow": allow_publish},
        "subscribe": {"allow": [f"{inbox_prefix(service_id)}.>"]},
    }


@dataclass(frozen=True)
class BrokerUser:
    service_id: str
    password: str
    publishes: Sequence[str] = field(default_factory=tuple)
    consumes: Sequence[str] = field(default_factory=tuple)


def nats_config(
    users: Iterable[BrokerUser],
    admin_password: str,
    *,
    system_password: str | None = None,
    store_dir: str = "/data",
    max_file_store: int = 2 * 1024**3,
    max_memory_store: int = 256 * 1024**2,
) -> str:
    """Render a nats-server configuration (JSON is valid NATS config syntax).

    With `system_password`, a `system` user in the SYS account can trigger a
    configuration reload, so new module users apply without a broker restart.
    """
    accounts_users: list[dict[str, Any]] = [{"user": "admin", "password": admin_password}]
    accounts_users += [
        {
            "user": user.service_id,
            "password": user.password,
            "permissions": broker_permissions(user.service_id, user.publishes, user.consumes),
        }
        for user in sorted(users, key=lambda item: item.service_id)
    ]
    config: dict[str, Any] = {
        "port": 4222,
        "http_port": 8222,
        "max_payload": 1024 * 1024,
        "jetstream": {
            "store_dir": store_dir,
            "max_file_store": max_file_store,
            "max_memory_store": max_memory_store,
        },
        "accounts": {"AGENTOS": {"jetstream": "enabled", "users": accounts_users}},
    }
    if system_password is not None:
        config["accounts"]["SYS"] = {"users": [{"user": "system", "password": system_password}]}
        config["system_account"] = "SYS"
    return json.dumps(config, indent=2)
