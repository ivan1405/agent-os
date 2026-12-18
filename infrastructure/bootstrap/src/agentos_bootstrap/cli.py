import argparse
import asyncio
import os
import sys
from pathlib import Path

from agentos_bootstrap.broker import provision_stream, reload_config
from agentos_bootstrap.catalog import load_catalog
from agentos_bootstrap.postgres import DatabaseGrant, connect_admin, provision_databases
from agentos_bootstrap.secret_files import generate_secrets


def _catalog_path() -> Path:
    return Path(os.environ.get("AGENTOS_CATALOG", "/app/catalog.json"))


def _secrets(args: argparse.Namespace) -> None:
    modules = load_catalog(_catalog_path())
    handled = generate_secrets(Path(args.dir), modules, chown=os.geteuid() == 0)
    print(f"secrets ready for {len(handled)} modules: {', '.join(handled) or '-'}")


def _postgres(args: argparse.Namespace) -> None:
    root = Path(args.secrets_dir)
    grants = [
        DatabaseGrant(module.database_name, (root / module.id / "db_password").read_text())
        for module in load_catalog(_catalog_path())
        if module.database
    ]
    admin_password = (root / "postgres" / "password").read_text()
    host = os.environ.get("AGENTOS_DATABASE_HOST", "postgres")
    port = int(os.environ.get("AGENTOS_DATABASE_PORT", "5432"))
    with connect_admin(host, port, admin_password) as conn:
        names = provision_databases(conn, grants)
    print(f"databases ready: {', '.join(names) or '-'}")


def _nats(args: argparse.Namespace) -> None:
    root = Path(args.secrets_dir)
    url = os.environ.get("AGENTOS_NATS_URL", "nats://nats:4222")
    asyncio.run(reload_config(url, (root / "system_password").read_text()))
    result = asyncio.run(
        provision_stream(
            url,
            (root / "admin_password").read_text(),
            max_age_days=int(os.environ.get("AGENTOS_EVENTS_MAX_AGE_DAYS", "30")),
            max_bytes=int(os.environ.get("AGENTOS_EVENTS_MAX_BYTES", str(1024**3))),
        )
    )
    print(f"configuration reloaded; stream EVENTS {result}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agentos-bootstrap")
    commands = parser.add_subparsers(dest="command", required=True)
    secrets = commands.add_parser("secrets", help="create missing secret files")
    secrets.add_argument("--dir", default="/secrets")
    secrets.set_defaults(handler=_secrets)
    postgres = commands.add_parser("postgres", help="create module databases and roles")
    postgres.add_argument("--secrets-dir", default="/secrets")
    postgres.set_defaults(handler=_postgres)
    broker = commands.add_parser("nats", help="create or update JetStream streams")
    broker.add_argument("--secrets-dir", default="/run/agentos")
    broker.set_defaults(handler=_nats)
    args = parser.parse_args(argv)
    try:
        args.handler(args)
    except Exception as exc:
        print(f"{args.command} failed: {type(exc).__name__}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
