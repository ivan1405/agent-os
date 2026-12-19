import argparse
import asyncio
import logging
import sys
import urllib.request
from pathlib import Path
from typing import Any

import yaml
from agentos_service_kit import configure_logging

from agentos_identity import SERVICE_ID

_log = logging.getLogger("agentos.identity.cli")
READY_URL = "http://127.0.0.1:8000/health/ready"


def _settings() -> Any:
    from agentos_identity.config import Settings

    return Settings.from_env()


def _api(_: argparse.Namespace) -> None:
    import uvicorn

    settings = _settings()
    configure_logging(SERVICE_ID, settings.log_level)
    uvicorn.run(
        "agentos_identity.main:create_app",
        factory=True,
        host="0.0.0.0",  # noqa: S104 - containers listen on all interfaces
        port=8000,
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=False,
    )


async def _seed(settings: Any) -> None:
    from sqlalchemy.ext.asyncio import create_async_engine

    from agentos_identity.adapters.passwords import Passwords
    from agentos_identity.adapters.seed import Developer, seed_dev_accounts
    from agentos_identity.adapters.store import IdentityStore

    engine = create_async_engine(settings.database_url)
    try:
        developer = (
            Developer(settings.dev_user_email, settings.dev_user_name, settings.dev_user_tenants)
            if settings.dev_user_email.strip()
            else None
        )
        await seed_dev_accounts(
            IdentityStore(engine),
            settings.dev_accounts_path,
            Passwords(),
            env=settings.env,
            samples=settings.sample_data,
            developer=developer,
        )
    finally:
        await engine.dispose()


def _migrate(args: argparse.Namespace) -> None:
    from agentos_identity.adapters.migrations import upgrade

    settings = _settings()
    configure_logging(SERVICE_ID, settings.log_level)
    upgrade(settings.database_url, Path(args.config))
    _log.info("migrations applied")
    if settings.development:
        asyncio.run(_seed(settings))


def _seed_command(_: argparse.Namespace) -> None:
    settings = _settings()
    configure_logging(SERVICE_ID, settings.log_level)
    asyncio.run(_seed(settings))


def _healthcheck(_: argparse.Namespace) -> None:
    try:
        with urllib.request.urlopen(READY_URL, timeout=3) as response:
            healthy = response.status == 200
    except OSError:
        healthy = False
    raise SystemExit(0 if healthy else 1)


def render_openapi(manifest_path: Path) -> str:
    from agentos_identity.main import contract_app

    document = contract_app(manifest_path).openapi()
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True)


def _openapi(args: argparse.Namespace) -> None:
    sys.stdout.write(render_openapi(Path(args.manifest)))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agentos-identity")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("api", help="serve the HTTP API on 0.0.0.0:8000").set_defaults(handler=_api)
    migrate = commands.add_parser("migrate", help="apply migrations; seed in development")
    migrate.add_argument("--config", default="alembic.ini")
    migrate.set_defaults(handler=_migrate)
    commands.add_parser("seed", help="seed development accounts").set_defaults(
        handler=_seed_command
    )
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
