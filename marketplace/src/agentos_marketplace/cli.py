import argparse
import asyncio
import signal

from agentos_service_kit import configure_logging

from agentos_marketplace.config import MODULE_ID, Settings


def migrate(settings: Settings) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(settings.migrations_dir))
    config.attributes["database_url"] = settings.database_url()
    command.upgrade(config, "head")


async def _worker(settings: Settings) -> None:
    from agentos_marketplace.worker import run_worker

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await run_worker(settings, stop)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agentos-marketplace")
    parser.add_argument("command", choices=["api", "worker", "migrate"])
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if args.command == "migrate":
        migrate(settings)
        return
    if args.command == "worker":
        configure_logging(MODULE_ID, settings.log_level)
        asyncio.run(_worker(settings))
        return
    import uvicorn

    from agentos_marketplace.main import create_app

    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",  # noqa: S104 - container port, published only through the gateway
        port=8000,
        log_config=None,
        access_log=False,
        proxy_headers=False,
    )
