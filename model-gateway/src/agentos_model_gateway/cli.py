import argparse
import os
import sys
import urllib.error
import urllib.request


def _api() -> None:
    import uvicorn

    uvicorn.run(
        "agentos_model_gateway.main:create_app",
        factory=True,
        host=os.environ.get("AGENTOS_HOST", "0.0.0.0"),  # noqa: S104
        port=int(os.environ.get("AGENTOS_PORT", "8000")),
        log_config=None,
        access_log=False,
        timeout_graceful_shutdown=10,
    )


def _healthcheck() -> None:
    port = os.environ.get("AGENTOS_PORT", "8000")
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health/ready", timeout=3) as response:
            ok = response.status == 200
    except (urllib.error.URLError, OSError):
        ok = False
    sys.exit(0 if ok else 1)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="agentos-model-gateway")
    parser.add_argument("command", choices=["api", "healthcheck"])
    args = parser.parse_args(argv)
    {"api": _api, "healthcheck": _healthcheck}[args.command]()


if __name__ == "__main__":
    main()
