import argparse

from agentos_registry.config import Settings


def migrate(settings: Settings) -> None:
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", str(settings.migrations_dir))
    config.attributes["database_url"] = settings.database_url()
    command.upgrade(config, "head")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agentos-registry")
    parser.add_argument("command", choices=["api", "migrate"])
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    if args.command == "migrate":
        migrate(settings)
        return
    import uvicorn

    from agentos_registry.main import create_app

    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",  # noqa: S104 - container port, published only through the gateway
        port=8000,
        log_config=None,
        access_log=False,
        proxy_headers=False,
    )
