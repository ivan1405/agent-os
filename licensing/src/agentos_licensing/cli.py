import argparse
import asyncio
import logging
import sys
import urllib.request
from pathlib import Path
from typing import Any

import yaml
from agentos_service_kit import configure_logging

from agentos_licensing import SERVICE_ID

_log = logging.getLogger("agentos.licensing.cli")
READY_URL = "http://127.0.0.1:8000/health/ready"


def _settings() -> Any:
    from agentos_licensing.config import Settings

    return Settings.from_env()


def _api(_: argparse.Namespace) -> None:
    import uvicorn

    settings = _settings()
    configure_logging(SERVICE_ID, settings.log_level)
    uvicorn.run(
        "agentos_licensing.main:create_app",
        factory=True,
        host="0.0.0.0",  # noqa: S104 - containers listen on all interfaces
        port=8000,
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=False,
    )


async def _grant_dev_licenses(settings: Any) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine

    from agentos_licensing.adapters.catalog import Catalog
    from agentos_licensing.adapters.cursors import Cursors
    from agentos_licensing.adapters.dev_accounts import dev_tenant_ids
    from agentos_licensing.adapters.store import LicensingStore
    from agentos_licensing.application.dev_licenses import grant_dev_licenses
    from agentos_licensing.application.service import LicensingService

    engine = create_async_engine(settings.database_url)
    try:
        service = LicensingService(
            LicensingStore(engine),
            Catalog.load(settings.catalog_path),
            Cursors.from_secret(settings.service_secret()),
        )
        await grant_dev_licenses(
            service,
            dev_tenant_ids(settings.dev_accounts_path, samples=settings.sample_data),
            env=settings.env,
        )
    finally:
        await engine.dispose()


def _migrate(args: argparse.Namespace) -> None:
    from agentos_licensing.adapters.migrations import upgrade

    settings = _settings()
    configure_logging(SERVICE_ID, settings.log_level)
    upgrade(settings.database_url, Path(args.config))
    _log.info("migrations applied")
    if settings.development and settings.dev_licenses == "all":
        asyncio.run(_grant_dev_licenses(settings))


def _healthcheck(_: argparse.Namespace) -> None:
    try:
        with urllib.request.urlopen(READY_URL, timeout=3) as response:
            healthy = response.status == 200
    except OSError:
        healthy = False
    raise SystemExit(0 if healthy else 1)


def render_openapi(manifest_path: Path) -> str:
    from agentos_licensing.main import contract_app

    document = contract_app(manifest_path).openapi()
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def _openapi(args: argparse.Namespace) -> None:
    sys.stdout.write(render_openapi(Path(args.manifest)))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agentos-licensing")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("api", help="serve the HTTP API on 0.0.0.0:8000").set_defaults(handler=_api)
    migrate = commands.add_parser(
        "migrate", help="apply migrations; grant development licences when enabled"
    )
    migrate.add_argument("--config", default="alembic.ini")
    migrate.set_defaults(handler=_migrate)
    commands.add_parser("healthcheck", help="exit 0 when /health/ready is 200").set_defaults(
        handler=_healthcheck
    )
    openapi = commands.add_parser("openapi", help="print the OpenAPI contract")
    openapi.add_argument("--manifest", default="module.yaml")
    openapi.set_defaults(handler=_openapi)
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except SystemExit:
        raise
    except Exception as exc:
        _log.error("command failed", extra={"fields": {"command": args.command}}, exc_info=exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
