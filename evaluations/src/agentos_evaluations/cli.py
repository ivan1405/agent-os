import argparse
import asyncio
import os
from pathlib import Path

import uvicorn
from agentos_service_kit import configure_logging
from alembic import command
from alembic.config import Config
from sqlalchemy import URL

from agentos_evaluations.application.service import MODULE_ID
from agentos_evaluations.settings import Settings


def alembic_config(url: URL | str) -> Config:
    default = Path(__file__).resolve().parents[2] / "alembic.ini"
    config = Config(os.environ.get("AGENTOS_ALEMBIC_CONFIG", str(default)))
    config.attributes["url"] = url
    return config


def migrate(url: URL | str) -> None:
    command.upgrade(alembic_config(url), "head")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog=f"agentos-{MODULE_ID}")
    parser.add_argument("command", choices=["api", "worker", "migrate"])
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    configure_logging(MODULE_ID, settings.log_level)
    if args.command == "migrate":
        migrate(settings.database_url())
    elif args.command == "worker":
        from agentos_evaluations import worker

        asyncio.run(worker.main(settings))
    else:
        from agentos_evaluations.main import build_container, create_app

        app = create_app(build_container(settings))
        uvicorn.run(app, host="0.0.0.0", port=8000, log_config=None, access_log=False)  # noqa: S104


if __name__ == "__main__":
    main()
