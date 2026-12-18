import argparse
import logging
import sys
import urllib.request

import yaml
from agentos_service_kit import configure_logging

from agentos_api_gateway import SERVICE_ID

_log = logging.getLogger("agentos.gateway.cli")
READY_URL = "http://127.0.0.1:8000/health/ready"


def _api(_: argparse.Namespace) -> None:
    import uvicorn

    from agentos_api_gateway.config import Settings

    configure_logging(SERVICE_ID, Settings.from_env().log_level)
    uvicorn.run(
        "agentos_api_gateway.main:create_app",
        factory=True,
        host="0.0.0.0",  # noqa: S104 - containers listen on all interfaces
        port=8000,
        log_config=None,
        access_log=False,
        server_header=False,
        proxy_headers=False,
    )


def _healthcheck(_: argparse.Namespace) -> None:
    try:
        with urllib.request.urlopen(READY_URL, timeout=3) as response:
            healthy = response.status == 200
    except OSError:
        healthy = False
    raise SystemExit(0 if healthy else 1)


def render_openapi() -> str:
    from agentos_api_gateway.main import contract_app

    return yaml.safe_dump(contract_app().openapi(), sort_keys=False, allow_unicode=True)


def _openapi(_: argparse.Namespace) -> None:
    sys.stdout.write(render_openapi())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agentos-api-gateway")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("api", help="serve on 0.0.0.0:8000").set_defaults(handler=_api)
    commands.add_parser("healthcheck", help="exit 0 when /health/ready is 200").set_defaults(
        handler=_healthcheck
    )
    commands.add_parser("openapi", help="print the OpenAPI contract").set_defaults(handler=_openapi)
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
