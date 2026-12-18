import json
import logging

import httpx
import pytest
from fastapi import FastAPI
from pydantic import BaseModel

from agentos_service_kit import (
    ApiError,
    CorrelationIdMiddleware,
    configure_logging,
    health_router,
    install_error_handlers,
    read_secret,
)
from agentos_service_kit.secrets import SecretUnavailableError


class Payload(BaseModel):
    name: str


def build_app() -> FastAPI:
    app = FastAPI()
    install_error_handlers(app)
    app.add_middleware(CorrelationIdMiddleware)

    async def ok() -> None:
        return None

    async def broken() -> None:
        raise ConnectionError("database down")

    app.include_router(health_router({"database": ok, "broker": broken}))

    @app.get("/conflict")
    async def conflict() -> None:
        raise ApiError(409, "conflict", "Version already published.")

    @app.post("/items")
    async def create(payload: Payload) -> dict[str, str]:
        return {"name": payload.name}

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret=hunter2")

    return app


@pytest.fixture
def client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=build_app(), raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def test_api_error_uses_contract_envelope_with_echoed_correlation_id(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/conflict", headers={"X-Correlation-Id": "req-123"})
    assert response.status_code == 409
    assert response.headers["x-correlation-id"] == "req-123"
    assert response.json() == {
        "error": {
            "code": "conflict",
            "message": "Version already published.",
            "correlation_id": "req-123",
        }
    }


async def test_malformed_correlation_id_is_replaced(client: httpx.AsyncClient) -> None:
    response = await client.get("/conflict", headers={"X-Correlation-Id": "bad id\nwith newline"})
    generated = response.headers["x-correlation-id"]
    assert generated != "bad id\nwith newline"
    assert len(generated) == 32
    assert response.json()["error"]["correlation_id"] == generated


async def test_validation_errors_name_fields_without_echoing_input(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post("/items", json={"name": 42, "extra": "sk-live-secret"})
    body = response.json()
    assert response.status_code == 422
    assert body["error"]["code"] == "validation_failed"
    assert body["error"]["details"] == [
        {"field": "name", "issue": "Input should be a valid string"}
    ]
    assert "sk-live-secret" not in response.text


async def test_unknown_route_maps_to_not_found_code(client: httpx.AsyncClient) -> None:
    response = await client.get("/missing")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_unhandled_error_hides_exception_text(client: httpx.AsyncClient) -> None:
    response = await client.get("/boom")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert "hunter2" not in response.text


async def test_readiness_reports_each_check_and_fails_when_one_fails(
    client: httpx.AsyncClient,
) -> None:
    live = await client.get("/health/live")
    ready = await client.get("/health/ready")
    assert live.status_code == 200
    assert ready.status_code == 503
    assert ready.json() == {"status": "not_ready", "checks": {"database": "ok", "broker": "failed"}}


async def test_access_log_is_json_without_query_string(
    client: httpx.AsyncClient, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("kit-test")
    await client.get("/conflict?token=abc", headers={"X-Correlation-Id": "req-9"})
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line]
    access = [line for line in lines if line["logger"] == "agentos.access"]
    assert access[-1]["service"] == "kit-test"
    assert access[-1]["path"] == "/conflict"
    assert access[-1]["status"] == 409
    assert access[-1]["correlation_id"] == "req-9"
    assert "token=abc" not in json.dumps(lines)
    logging.getLogger().handlers = []


def test_read_secret_strips_and_reports_missing_files_by_name(tmp_path: object) -> None:
    from pathlib import Path

    base = Path(str(tmp_path))
    (base / "db_password").write_text("s3cret\n", encoding="utf-8")
    (base / "empty").write_text("\n", encoding="utf-8")
    assert read_secret(base / "db_password") == "s3cret"
    with pytest.raises(SecretUnavailableError, match="empty is empty"):
        read_secret(base / "empty")
    with pytest.raises(SecretUnavailableError, match="nope is not readable"):
        read_secret(base / "nope")
