import argparse
import asyncio
import os
from pathlib import Path

from agentos_service_kit import configure_logging

from agentos_observability.settings import MODULE_ID, Settings


def _migrate(settings: Settings) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(os.environ.get("AGENTOS_ALEMBIC_INI", "alembic.ini"))
    config.attributes["url"] = settings.database_url()
    command.upgrade(config, "head")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog=f"agentos-{MODULE_ID}")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("api", help="serve the HTTP API on 0.0.0.0:8000")
    sub.add_parser("worker", help="run the projection consumers and the backfill runner")
    sub.add_parser("migrate", help="apply database migrations")
    openapi = sub.add_parser("openapi", help="print the OpenAPI document as YAML")
    openapi.add_argument("--output", type=Path)
    args = parser.parse_args(argv)

    if args.command == "openapi":
        import yaml

        from agentos_observability.main import create_app

        document = yaml.safe_dump(create_app().openapi(), sort_keys=False, allow_unicode=True)
        if args.output:
            args.output.write_text(document)
        else:
            print(document, end="")
        return

    settings = Settings.from_env()
    configure_logging(MODULE_ID, settings.log_level)
    if args.command == "api":
        import uvicorn

        from agentos_observability.main import create_app

        uvicorn.run(create_app(), host="0.0.0.0", port=8000, log_config=None)  # noqa: S104
    elif args.command == "worker":
        from agentos_observability.worker import run_worker

        asyncio.run(run_worker(settings))
    else:
        _migrate(settings)


if __name__ == "__main__":
    main()
