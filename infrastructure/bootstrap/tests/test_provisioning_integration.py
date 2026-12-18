import os
from collections.abc import Callable, Iterator
from pathlib import Path

import nats
import psycopg
import pytest
from agentos_messaging import inbox_prefix
from conftest import MODULES
from psycopg import sql

from agentos_bootstrap.broker import provision_stream, reload_config
from agentos_bootstrap.catalog import Module
from agentos_bootstrap.postgres import DatabaseGrant, provision_databases
from agentos_bootstrap.secret_files import generate_secrets

pytestmark = pytest.mark.integration


@pytest.fixture
def admin() -> Iterator[psycopg.Connection[tuple[object, ...]]]:
    url = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AGENTOS_TEST_DATABASE_URL is not set")
    conn = psycopg.connect(url.replace("postgresql+psycopg://", "postgresql://"), autocommit=True)
    yield conn
    for name in ("bt_alpha", "bt_beta"):
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )
        conn.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))
    conn.close()


def _connect(
    admin: psycopg.Connection[tuple[object, ...]], user: str, password: str, dbname: str
) -> psycopg.Connection[tuple[object, ...]]:
    info = admin.info
    return psycopg.connect(
        host=info.host,
        port=info.port,
        user=user,
        password=password,
        dbname=dbname,
        connect_timeout=5,
    )


def test_each_module_role_reaches_only_its_own_database(
    admin: psycopg.Connection[tuple[object, ...]],
) -> None:
    grants = [DatabaseGrant("bt_alpha", "alpha-pw"), DatabaseGrant("bt_beta", "beta-pw")]
    assert provision_databases(admin, grants) == ["bt_alpha", "bt_beta"]
    assert provision_databases(admin, grants) == ["bt_alpha", "bt_beta"]

    with _connect(admin, "bt_alpha", "alpha-pw", "bt_alpha") as own:
        own.execute("CREATE TABLE agents (id int primary key)")
        own.commit()
    with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
        _connect(admin, "bt_alpha", "alpha-pw", "bt_beta")
    with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
        _connect(admin, "bt_beta", "beta-pw", "postgres")


def test_provisioning_applies_a_changed_password(
    admin: psycopg.Connection[tuple[object, ...]],
) -> None:
    provision_databases(admin, [DatabaseGrant("bt_alpha", "old-pw")])
    provision_databases(admin, [DatabaseGrant("bt_alpha", "new-pw")])
    with _connect(admin, "bt_alpha", "new-pw", "bt_alpha") as conn:
        assert conn.execute("SELECT current_user").fetchone() == ("bt_alpha",)


async def test_stream_is_created_then_updated_and_modules_can_publish(
    tmp_path: Path, nats_server_factory: Callable[[Path], str]
) -> None:
    generate_secrets(tmp_path, MODULES, chown=False)
    url = nats_server_factory(tmp_path / "nats")
    admin_password = (tmp_path / "nats/admin_password").read_text()

    assert await provision_stream(url, admin_password, max_age_days=7) == "created"
    assert await provision_stream(url, admin_password, max_age_days=14) == "updated"

    registry = await nats.connect(
        url,
        user="registry",
        password=(tmp_path / "registry/broker_password").read_text(),
        inbox_prefix=inbox_prefix("registry"),
    )
    ack = await registry.jetstream().publish("events.agent.registered.v1", b"{}", stream="EVENTS")
    assert (ack.stream, ack.seq) == ("EVENTS", 1)
    await registry.close()

    connection = await nats.connect(url, user="admin", password=admin_password)
    info = await connection.jetstream().stream_info("EVENTS")
    assert (info.config.subjects, info.config.max_age, info.config.duplicate_window) == (
        ["events.>"],
        14 * 86_400,
        120,
    )
    await connection.close()


async def test_module_added_to_a_running_broker_can_connect_after_reload(
    tmp_path: Path, nats_server_factory: Callable[[Path], str]
) -> None:
    generate_secrets(tmp_path, MODULES, chown=False)
    url = nats_server_factory(tmp_path / "nats")
    finops = Module("finops", database=True, publishes=(), consumes=("usage.recorded.v1",))
    generate_secrets(tmp_path, [*MODULES, finops], chown=False)
    password = (tmp_path / "finops/broker_password").read_text()

    with pytest.raises(nats.errors.Error, match="Authorization Violation"):
        await nats.connect(url, user="finops", password=password, allow_reconnect=False)
    await reload_config(url, (tmp_path / "nats/system_password").read_text())

    connection = await nats.connect(
        url, user="finops", password=password, inbox_prefix=inbox_prefix("finops")
    )
    assert connection.is_connected
    await connection.close()
