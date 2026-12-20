"""`agentos-ingestion api|worker|migrate`."""

import argparse
import asyncio
import signal
import sys

from agentos_ingestion.config import MODULE_ID, Settings, load_settings


def migrate(settings: Settings, url: str | None = None) -> None:
    from agentos_service_kit import read_secret
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(settings.migrations_path))
    config.attributes["url"] = url or settings.database_url(
        read_secret(settings.secrets_dir / "db_password")
    )
    command.upgrade(config, "head")


async def run_worker(settings: Settings) -> None:
    import httpx
    from agentos_messaging.jetstream import JetStreamBroker
    from agentos_messaging.outbox import OutboxRelay
    from agentos_service_kit import configure_logging, read_secret
    from sqlalchemy.ext.asyncio import create_async_engine

    from agentos_ingestion.adapters.connection_secrets import ConnectionSecrets
    from agentos_ingestion.adapters.tables import event_outbox
    from agentos_ingestion.application.importer import Importer
    from agentos_ingestion.connectors.oauth import OAuthProviders
    from agentos_ingestion.connectors.remote import connectors
    from agentos_ingestion.main import build_auth
    from agentos_ingestion.workers.remote import RemotePoller
    from agentos_ingestion.workers.worker import Worker

    configure_logging(MODULE_ID, settings.log_level)
    secrets = settings.secrets_dir
    engine = create_async_engine(
        settings.database_url(read_secret(secrets / "db_password")),
        pool_pre_ping=True,
        hide_parameters=True,
    )
    http = httpx.AsyncClient()
    service_secret = read_secret(secrets / "service_secret")
    auth = build_auth(settings, service_secret, http)
    assert auth.entitlements is not None
    broker = await JetStreamBroker.connect(
        settings.nats_url,
        service_id=MODULE_ID,
        user=MODULE_ID,
        password=read_secret(secrets / "broker_password"),
    )
    roots = {root.name: root for root in settings.roots}
    remote_http = httpx.AsyncClient(trust_env=False)
    worker = Worker(
        engine,
        Importer(engine, roots, settings.limits),
        auth.entitlements,
        poll_seconds=settings.poll_seconds,
        roots=settings.roots,
        source_poll_seconds=settings.source_poll_seconds,
    )
    remote = RemotePoller(
        engine,
        ConnectionSecrets(service_secret),
        connectors(remote_http),
        auth.entitlements,
        OAuthProviders(remote_http, settings.public_url, settings.oauth_clients),
    )
    relay = OutboxRelay(engine, event_outbox, broker)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    try:
        await asyncio.gather(
            worker.run(stop), remote.run(stop, settings.poll_seconds), relay.run(stop)
        )
    finally:
        await broker.close()
        await http.aclose()
        await remote_http.aclose()
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentos-ingestion")
    parser.add_argument("command", choices=["api", "worker", "migrate"])
    args = parser.parse_args(argv)
    settings = load_settings()
    if args.command == "migrate":
        migrate(settings)
    elif args.command == "worker":
        asyncio.run(run_worker(settings))
    else:
        import uvicorn

        uvicorn.run(
            "agentos_ingestion.main:create_app",
            factory=True,
            host="0.0.0.0",  # noqa: S104 - container network only; Compose publishes the gateway
            port=8000,
            log_config=None,
            proxy_headers=False,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
