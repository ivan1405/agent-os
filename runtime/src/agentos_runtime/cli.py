import argparse
import asyncio
import os
import sys
import urllib.error
import urllib.request

from agentos_runtime.config import Settings


def _api() -> None:
    import uvicorn

    uvicorn.run(
        "agentos_runtime.main:create_app",
        factory=True,
        host=os.environ.get("AGENTOS_HOST", "0.0.0.0"),  # noqa: S104
        port=int(os.environ.get("AGENTOS_PORT", "8000")),
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=10,
    )


def _worker() -> None:
    from agentos_runtime.worker import run_worker

    asyncio.run(run_worker(Settings.from_env()))


def _migrate() -> None:
    from agentos_runtime.migrate import upgrade

    upgrade(Settings.from_env().database())


def _healthcheck() -> None:
    port = os.environ.get("AGENTOS_PORT", "8000")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health/ready", timeout=3) as response:
            ok = response.status == 200
    except (urllib.error.URLError, OSError):
        ok = False
    sys.exit(0 if ok else 1)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agentos-runtime")
    parser.add_argument("command", choices=["api", "worker", "migrate", "healthcheck"])
    args = parser.parse_args(argv)
    {"api": _api, "worker": _worker, "migrate": _migrate, "healthcheck": _healthcheck}[
        args.command
    ]()


if __name__ == "__main__":
    main()
