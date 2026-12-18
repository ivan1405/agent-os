"""Runs the real CLI entry point (uvicorn, env settings, secret files) against a fake core."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from tests.conftest import TENANT

pytestmark = pytest.mark.integration


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


@pytest.fixture
def fake_core(jwks: dict[str, Any], service_token: Callable[[str], str]) -> Iterator[str]:
    app = FastAPI()

    @app.get("/internal/v1/jwks")
    def keys() -> dict[str, Any]:
        return jwks

    @app.post("/internal/v1/service-tokens")
    def tokens(body: dict[str, str]) -> dict[str, Any]:
        return {"access_token": service_token(body["service_id"]), "expires_in": 300}

    @app.get("/internal/v1/entitlements/{tenant}/{entitlement}")
    def entitlement(tenant: str, entitlement: str) -> dict[str, str]:
        return {"status": "active"}

    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


def test_cli_serves_completions_and_logs_only_metadata(
    fake_core: str, secrets_dir: Path, service_token: Callable[[str], str]
) -> None:
    port = free_port()
    env = os.environ | {
        "AGENTOS_HOST": "127.0.0.1",
        "AGENTOS_PORT": str(port),
        "AGENTOS_SECRETS_DIR": str(secrets_dir),
        "AGENTOS_IDENTITY_URL": fake_core,
        "AGENTOS_LICENSING_URL": fake_core,
    }
    command = [sys.executable, "-m", "agentos_model_gateway.cli"]
    process = subprocess.Popen(
        [*command, "api"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    )
    try:
        base = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if httpx.get(f"{base}/health/ready").status_code == 200:
                    break
            except httpx.TransportError:
                time.sleep(0.1)
        healthcheck = subprocess.run([*command, "healthcheck"], env=env, check=False)
        response = httpx.post(
            f"{base}/internal/v1/completions",
            json={
                "tenant_id": TENANT,
                "request_id": "run_77:step_1",
                "provider": "local",
                "model": "sim-small",
                "instructions": "SYNTHETIC-INSTRUCTIONS-1",
                "messages": [{"role": "user", "text": "SYNTHETIC-INPUT-2"}],
            },
            headers={"Authorization": f"Bearer {service_token('runtime')}"},
        )
    finally:
        process.terminate()
        output, _ = process.communicate(timeout=10)

    assert healthcheck.returncode == 0
    assert response.status_code == 200
    assert response.json()["simulated"] is True
    lines = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    served = [line for line in lines if line.get("msg") == "completion served"]
    assert len(served) == 1
    assert served[0]["service"] == "model-gateway"
    assert served[0]["request_id"] == "run_77:step_1"
    assert "SYNTHETIC-INSTRUCTIONS-1" not in output
    assert "SYNTHETIC-INPUT-2" not in output
    assert response.json()["output"]["text"] not in output
