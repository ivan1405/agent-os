"""HTTP behavior through the real app, database and auth stack (identity and licensing faked at HTTP)."""

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx
import pytest
import yaml
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_ingestion.adapters.connection_secrets import ConnectionSecrets
from agentos_ingestion.config import Limits, OAuthClient, RootConfig, load_settings
from agentos_ingestion.connectors.oauth import OAuthProviders
from agentos_ingestion.connectors.remote import connectors
from agentos_ingestion.domain.cursor import CursorCodec, derive_key
from agentos_ingestion.main import Services, create_app
from agentos_ingestion.workers.remote import RemotePoller
from agentos_ingestion.workers.worker import Worker

from .support import (
    ADA,
    ALAN,
    CONTOSO,
    GRACE,
    MAYA,
    MODULE,
    NORTHWIND,
    SENTINELS,
    Platform,
    dump_tables,
    make_worker,
)

pytestmark = pytest.mark.integration
FIXTURES = MODULE / "fixtures"
AGENT = "7a1b2c3d-0000-4000-8000-00000000000a"
OTHER_AGENT = "7a1b2c3d-0000-4000-8000-00000000000b"
SESSION_1 = "5c0f6d1e-2b7a-4c1d-9e30-7a1f2b3c4d01"
SESSION_2 = "5c0f6d1e-2b7a-4c1d-9e30-7a1f2b3c4d02"
NO_TOKENS = dict.fromkeys(["input_uncached", "cache_read", "cache_write", "output", "reasoning"])
CONNECTION_SECRETS = ConnectionSecrets("test-service-key")


@dataclass
class Api:
    client: httpx.AsyncClient
    platform: Platform
    worker: Worker
    engine: AsyncEngine

    def admin(self) -> dict[str, str]:
        return self.platform.user(ADA, NORTHWIND, "admin")

    def builder(self) -> dict[str, str]:
        return self.platform.user(GRACE, NORTHWIND, "builder")

    def viewer(self) -> dict[str, str]:
        return self.platform.user(ALAN, NORTHWIND, "viewer")

    def other(self) -> dict[str, str]:
        return self.platform.user(MAYA, CONTOSO, "admin")

    async def source(self, root: str, kind: str, name: str | None = None) -> dict[str, Any]:
        response = await self.client.post(
            "/api/v1/ingestion/sources",
            json={"name": name or root, "kind": kind, "root": root},
            headers=self.admin(),
        )
        assert response.status_code == 201, response.text
        return dict(response.json())

    async def imported(self, source_id: str, mode: str = "incremental") -> dict[str, Any]:
        response = await self.client.post(
            f"/api/v1/ingestion/sources/{source_id}/imports",
            json={"mode": mode},
            headers=self.builder(),
        )
        assert response.status_code == 202, response.text
        assert str(await self.worker.run_once()) == response.json()["id"]
        run = await self.client.get(
            f"/api/v1/ingestion/imports/{response.json()['id']}", headers=self.viewer()
        )
        return dict(run.json())


@pytest.fixture
async def api(engine: AsyncEngine) -> AsyncIterator[Api]:
    platform = Platform()
    http = platform.http()
    settings = load_settings(
        {"AGENTOS_INGESTION_FIXTURES_DIR": str(FIXTURES), "AGENTOS_INGESTION_FIXTURES": "on"}
    )
    roots = {root.name: root for root in settings.roots}
    roots["contoso-only"] = RootConfig(
        "contoso-only", "codex", FIXTURES / "codex", frozenset({CONTOSO})
    )
    services = Services(
        engine=engine,
        auth=platform.auth(http),
        cursors=CursorCodec(derive_key("s" * 32, "ingestion-cursor-v1")),
        roots=roots,
        credentials=CONNECTION_SECRETS,
    )
    app = create_app(settings, services)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://ingestion") as client:
        yield Api(client, platform, make_worker(engine, roots, Limits(settle_seconds=0)), engine)
    await http.aclose()


async def test_served_schema_declares_the_same_request_bodies_as_the_contract(api: Api) -> None:
    contract = yaml.safe_load(
        (MODULE.parent / "contracts" / "http" / "ingestion" / "v1" / "openapi.yaml").read_text()
    )
    live = (await api.client.get("/openapi.json")).json()

    def with_body(spec: dict[str, Any]) -> list[str]:
        return sorted(
            f"{method.upper()} {path}"
            for path, operations in spec["paths"].items()
            for method, operation in operations.items()
            if method != "parameters" and "requestBody" in operation
        )

    expected = [
        "PATCH /api/v1/ingestion/sources/{source_id}",
        "POST /api/v1/ingestion/batches",
        "POST /api/v1/ingestion/connections",
        "POST /api/v1/ingestion/connections/sign-in",
        "POST /api/v1/ingestion/connections/sign-in/complete",
        "POST /api/v1/ingestion/sources",
        "POST /api/v1/ingestion/sources/{source_id}/imports",
        "PUT /api/v1/ingestion/connections/{connection_id}/scope",
        "PUT /api/v1/ingestion/projects/{project_key}/mapping",
    ]
    assert (with_body(contract), with_body(live)) == (expected, expected)
    batch = live["paths"]["/api/v1/ingestion/batches"]["post"]["requestBody"]
    assert batch["required"] is True
    assert batch["content"]["application/json"]["schema"]["required"] == [
        "schema_version",
        "source_id",
    ]


async def test_connection_inventory_is_private_polled_and_removable(api: Api) -> None:
    path = "/api/v1/ingestion/connections"
    body = {"name": "API activity", "kind": "openai", "token": "test-admin-key"}
    assert (await api.client.post(path, json=body, headers=api.viewer())).status_code == 403
    response = await api.client.post(path, json=body, headers=api.builder())
    assert response.status_code == 201, response.text
    connection = response.json()
    assert "test-admin-key" not in response.text
    assert (connection["agents"], connection["last_sync_at"], connection["failure"]) == (
        [],
        None,
        None,
    )
    url = f"{path}/{connection['id']}"
    assert (await api.client.delete(url, headers=api.other())).status_code == 404
    assert (await api.client.delete(url, headers=api.admin())).status_code == 404
    assert (await api.client.get(path, headers=api.other())).json() == {
        "items": [],
        "next_cursor": None,
    }
    assert (await api.client.get("/api/v1/ingestion/sources", headers=api.viewer())).json()[
        "items"
    ] == []

    async with api.engine.connect() as conn:
        ciphertext = await conn.scalar(text("SELECT credential FROM remote_connections"))
    assert isinstance(ciphertext, bytes) and b"test-admin-key" not in ciphertext

    requests: list[str] = []

    def provider(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer test-admin-key"
        requests.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "agent_test",
                        "name": "Triage assistant",
                        "model": "gpt-5",
                        "instructions": "Synthetic private prompt",
                        "updated_at": 1,
                    }
                ],
                "has_more": False,
            },
        )

    async with (
        api.platform.http() as auth_http,
        httpx.AsyncClient(transport=httpx.MockTransport(provider)) as provider_http,
    ):
        entitlements = api.platform.auth(auth_http).entitlements
        assert entitlements is not None
        poller = RemotePoller(
            api.engine, CONNECTION_SECRETS, connectors(provider_http), entitlements
        )
        assert await poller.run_once() == UUID(connection["id"])
        assert await poller.run_once() is None
    assert requests == ["/v1/agents"]
    assert (await api.client.get(path, headers=api.viewer())).json()["items"] == []
    assert (await api.client.get(path, headers=api.admin())).json()["items"] == []
    response = await api.client.get(path, headers=api.builder())
    synced = response.json()["items"][0]
    assert synced["last_sync_at"]
    assert synced["agents"] == [
        {
            "external_id": "agent_test",
            "name": "Triage assistant",
            "description": None,
            "model": "gpt-5",
            "updated_at": "1970-01-01T00:00:01+00:00",
        }
    ]
    assert "Synthetic private prompt" not in response.text
    tools_path = "/api/v1/ingestion/tools"
    assert (await api.client.get(tools_path, headers=api.builder())).json() == {"items": []}
    source = f"/api/v1/ingestion/sources/{connection['id']}"
    assert (await api.client.get(source, headers=api.admin())).status_code == 404
    assert (
        await api.client.patch(source, json={"agent_id": AGENT}, headers=api.admin())
    ).status_code == 404
    assert (await api.client.delete(url, headers=api.builder())).status_code == 204
    assert (await api.client.get(tools_path, headers=api.viewer())).json() == {"items": []}
    async with api.engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM remote_connections")) == 0


async def test_fixture_import_reports_status_quarantine_and_sessions(api: Api) -> None:
    roots = await api.client.get("/api/v1/ingestion/roots", headers=api.viewer())
    assert [r["name"] for r in roots.json()["items"]] == ["fixtures-claude-code", "fixtures-codex"]
    source = await api.source("fixtures-claude-code", "claude_code")
    assert source["status"]["state"] == "never_synced"
    run = await api.imported(source["id"])
    assert (run["status"], run["counts"], run["usage_recorded"]) == (
        "succeeded",
        {"accepted": 9, "duplicate": 0, "skipped": 2, "failed": 2},
        4,
    )
    status = (
        await api.client.get(f"/api/v1/ingestion/sources/{source['id']}", headers=api.viewer())
    ).json()["status"]
    assert (status["state"], status["totals"], status["quarantined"], status["files_tracked"]) == (
        "ok",
        {"accepted": 9, "duplicate": 0, "skipped": 2, "failed": 2},
        2,
        2,
    )
    quarantine = await api.client.get(
        f"/api/v1/ingestion/sources/{source['id']}/quarantine", headers=api.viewer()
    )
    assert sorted((q["code"], q["line"]) for q in quarantine.json()["items"]) == [
        ("invalid_json", 6),
        ("invalid_usage", 3),
    ]
    retry = await api.imported(source["id"], "retry")
    assert (retry["mode"], retry["counts"]) == (
        "retry",
        {"accepted": 0, "duplicate": 0, "skipped": 0, "failed": 0},
    )
    sessions = (await api.client.get("/api/v1/ingestion/sessions", headers=api.viewer())).json()[
        "items"
    ]
    summary = sorted(
        (s["session_id"], s["message_count"], s["usage_record_count"], s["tool_names"])
        for s in sessions
    )
    assert summary == [
        ("5c0f6d1e-2b7a-4c1d-9e30-7a1f2b3c4d01", 5, 3, ["Bash"]),
        ("5c0f6d1e-2b7a-4c1d-9e30-7a1f2b3c4d02", 2, 1, []),
    ]
    bodies = json.dumps([sessions, quarantine.json(), status])
    for sentinel in SENTINELS:
        assert sentinel not in bodies


async def test_usage_export_pages_with_stable_cursors_inside_a_snapshot(api: Api) -> None:
    claude = await api.source("fixtures-claude-code", "claude_code")
    await api.imported(claude["id"])
    first = await api.client.get(
        "/api/v1/ingestion/usage", params={"limit": 2}, headers=api.viewer()
    )
    body = first.json()
    assert (len(body["items"]), body["snapshot"]["boundary"]) == (2, "4")
    assert [item["sequence"] for item in body["items"]] == [1, 2]
    codex = await api.source("fixtures-codex", "codex")
    await api.imported(codex["id"])
    params = {"limit": 2, "cursor": body["next_cursor"]}
    second = (
        await api.client.get("/api/v1/ingestion/usage", params=params, headers=api.viewer())
    ).json()
    replay = (
        await api.client.get("/api/v1/ingestion/usage", params=params, headers=api.viewer())
    ).json()
    assert second == replay
    assert ([i["sequence"] for i in second["items"]], second["next_cursor"]) == ([3, 4], None)
    assert {i["source"]["kind"] for i in second["items"]} == {"claude_code"}
    unconfirmed = [i for i in body["items"] + second["items"] if not i["confirmed"]]
    assert [(i["invocation_id"], i["missing_categories"]) for i in unconfirmed] == [
        ("msg_synthetic_a3", ["cache_read", "cache_write", "reasoning"])
    ]
    newer = (
        await api.client.get(
            "/api/v1/ingestion/usage", params={"since_boundary": "4"}, headers=api.viewer()
        )
    ).json()
    assert ([i["sequence"] for i in newer["items"]], newer["snapshot"]["boundary"]) == (
        [5, 6, 7],
        "7",
    )
    assert [i["tokens"] for i in newer["items"]] == [
        {
            "input_uncached": 1000,
            "cache_read": 200,
            "cache_write": 0,
            "output": 300,
            "reasoning": 120,
        },
        {
            "input_uncached": 1000,
            "cache_read": 800,
            "cache_write": 0,
            "output": 400,
            "reasoning": 130,
        },
        {
            "input_uncached": 600,
            "cache_read": 900,
            "cache_write": 0,
            "output": 300,
            "reasoning": 50,
        },
    ]
    assert newer["items"][0]["pricing"] == {
        "status": "unpriced",
        "currency": "USD",
        "rate_version": None,
        "estimated_cost": None,
    }
    filtered = await api.client.get(
        "/api/v1/ingestion/usage",
        params={"occurred_from": "2026-11-04T00:00:00Z"},
        headers=api.viewer(),
    )
    assert [i["source"]["kind"] for i in filtered.json()["items"]] == ["codex", "codex", "codex"]
    mismatched = await api.client.get(
        "/api/v1/ingestion/usage",
        params={"cursor": body["next_cursor"], "since_boundary": "1"},
        headers=api.viewer(),
    )
    assert mismatched.status_code == 400


async def test_other_tenants_get_404_and_cannot_reuse_cursors(api: Api) -> None:
    source = await api.source("fixtures-claude-code", "claude_code")
    run = await api.imported(source["id"])
    sessions = (await api.client.get("/api/v1/ingestion/sessions", headers=api.viewer())).json()[
        "items"
    ]
    page = (
        await api.client.get("/api/v1/ingestion/usage", params={"limit": 1}, headers=api.viewer())
    ).json()
    other = api.other()
    for path in (
        f"/api/v1/ingestion/sources/{source['id']}",
        f"/api/v1/ingestion/sources/{source['id']}/quarantine",
        f"/api/v1/ingestion/sources/{source['id']}/imports",
        f"/api/v1/ingestion/imports/{run['id']}",
        f"/api/v1/ingestion/sessions/{sessions[0]['id']}",
    ):
        response = await api.client.get(path, headers=other)
        assert (path, response.status_code, response.json()["error"]["code"]) == (
            path,
            404,
            "not_found",
        )
    patched = await api.client.patch(
        f"/api/v1/ingestion/sources/{source['id']}", json={"enabled": False}, headers=other
    )
    started = await api.client.post(
        f"/api/v1/ingestion/sources/{source['id']}/imports", json={"mode": "rescan"}, headers=other
    )
    assert (patched.status_code, started.status_code) == (404, 404)
    stolen = await api.client.get(
        "/api/v1/ingestion/usage", params={"cursor": page["next_cursor"]}, headers=other
    )
    assert (stolen.status_code, stolen.json()["error"]["code"]) == (400, "bad_request")
    empty = (await api.client.get("/api/v1/ingestion/usage", headers=other)).json()
    assert (empty["items"], empty["snapshot"]["boundary"]) == ([], "0")
    assert (await api.client.get("/api/v1/ingestion/sessions", headers=other)).json()["items"] == []
    northwind_roots = await api.client.get("/api/v1/ingestion/roots", headers=api.viewer())
    assert "contoso-only" not in [r["name"] for r in northwind_roots.json()["items"]]
    denied = await api.client.post(
        "/api/v1/ingestion/sources",
        json={"name": "x", "kind": "codex", "root": "contoso-only"},
        headers=api.admin(),
    )
    assert denied.status_code == 404


async def test_roles_licensing_and_correlation(api: Api) -> None:
    body = {"name": "c", "kind": "claude_code", "root": "fixtures-claude-code"}
    viewer = await api.client.post("/api/v1/ingestion/sources", json=body, headers=api.viewer())
    assert (viewer.status_code, viewer.json()["error"]["code"]) == (403, "forbidden")
    unauthenticated = await api.client.get("/api/v1/ingestion/sources")
    assert unauthenticated.status_code == 401
    api.platform.entitlements[NORTHWIND] = "expired"
    unlicensed = await api.client.get(
        "/api/v1/ingestion/sources", headers={**api.viewer(), "X-Correlation-Id": "corr-test-1"}
    )
    assert (unlicensed.status_code, unlicensed.json()["error"]["code"]) == (
        403,
        "module_not_licensed",
    )
    assert unlicensed.headers["x-correlation-id"] == "corr-test-1"
    assert unlicensed.json()["error"]["correlation_id"] == "corr-test-1"
    api.platform.entitlements[NORTHWIND] = "active"
    api.platform.licensing_down = True
    down = await api.client.get("/api/v1/ingestion/sources", headers=api.viewer())
    assert (down.status_code, down.json()["error"]["code"]) == (503, "dependency_unavailable")
    api.platform.licensing_down = False
    live = await api.client.get("/health/live")
    ready = await api.client.get("/health/ready")
    assert (live.status_code, ready.status_code) == (200, 200)


async def test_internal_export_is_for_finops_and_observability_and_rechecks_the_license(
    api: Api,
) -> None:
    source = await api.source("fixtures-codex", "codex")
    await api.imported(source["id"])
    path = f"/internal/v1/tenants/{NORTHWIND}/usage"
    finops = {"Authorization": f"Bearer {api.platform.service('finops')}"}
    ok = await api.client.get(path, headers=finops)
    assert ([i["sequence"] for i in ok.json()["items"]], ok.json()["snapshot"]["boundary"]) == (
        [1, 2, 3],
        "3",
    )
    registry = await api.client.get(
        path, headers={"Authorization": f"Bearer {api.platform.service('registry')}"}
    )
    user = await api.client.get(path, headers=api.admin())
    assert (registry.status_code, user.status_code) == (403, 403)
    contoso = await api.client.get(f"/internal/v1/tenants/{CONTOSO}/usage", headers=finops)
    assert contoso.json()["items"] == []
    api.platform.entitlements[NORTHWIND] = "revoked"
    revoked = await api.client.get(path, headers=finops)
    assert (revoked.status_code, revoked.json()["error"]["code"]) == (403, "module_not_licensed")


async def test_owner_maps_projects_and_sources_while_unmapped_data_stays_visible(api: Api) -> None:
    claude = await api.source("fixtures-claude-code", "claude_code")
    projects = (await api.client.get("/api/v1/ingestion/projects", headers=api.viewer())).json()[
        "items"
    ]
    assert projects == []
    await api.imported(claude["id"])
    projects = (await api.client.get("/api/v1/ingestion/projects", headers=api.viewer())).json()[
        "items"
    ]
    assert len(projects) == 2
    key = projects[0]["project_key"]
    builder = await api.client.put(
        f"/api/v1/ingestion/projects/{key}/mapping", json={"agent_id": AGENT}, headers=api.builder()
    )
    assert builder.status_code == 403
    mapped = await api.client.put(
        f"/api/v1/ingestion/projects/{key}/mapping",
        json={"agent_id": AGENT, "alias": "Ledger bot"},
        headers=api.admin(),
    )
    assert (mapped.status_code, mapped.json()["agent_id"], mapped.json()["alias"]) == (
        200,
        AGENT,
        "Ledger bot",
    )
    assert mapped.json()["label"] == projects[0]["label"]
    unknown = await api.client.put(
        "/api/v1/ingestion/projects/prj_00000000000000000000/mapping",
        json={"agent_id": AGENT},
        headers=api.admin(),
    )
    assert unknown.status_code == 404
    with_agent = (
        await api.client.get(
            "/api/v1/ingestion/sessions", params={"mapped": "true"}, headers=api.viewer()
        )
    ).json()
    without = (
        await api.client.get(
            "/api/v1/ingestion/sessions", params={"mapped": "false"}, headers=api.viewer()
        )
    ).json()
    assert (len(with_agent["items"]), len(without["items"])) == (1, 1)
    assert with_agent["items"][0]["agent_id"] == AGENT
    codex = await api.source("fixtures-codex", "codex")
    patched = await api.client.patch(
        f"/api/v1/ingestion/sources/{codex['id']}", json={"agent_id": AGENT}, headers=api.builder()
    )
    assert patched.status_code == 403
    patched = await api.client.patch(
        f"/api/v1/ingestion/sources/{codex['id']}", json={"agent_id": AGENT}, headers=api.admin()
    )
    assert patched.json()["agent_id"] == AGENT
    await api.imported(codex["id"])
    usage = (await api.client.get("/api/v1/ingestion/usage", headers=api.viewer())).json()["items"]
    assert [i["source"]["agent_id"] for i in usage if i["source"]["kind"] == "codex"] == [
        AGENT,
        AGENT,
        AGENT,
    ]


async def test_normalized_batches_deduplicate_and_reject_items_individually(api: Api) -> None:
    created = await api.client.post(
        "/api/v1/ingestion/sources",
        json={"name": "ci-exporter", "kind": "normalized_batch"},
        headers=api.admin(),
    )
    source_id = created.json()["id"]
    batch = {
        "schema_version": 1,
        "source_id": source_id,
        "sessions": [{"kind": "codex", "session_id": "batch-s1", "project": "billing"}],
        "usage": [
            {
                "kind": "codex",
                "session_id": "batch-s1",
                "invocation_id": f"call-{n}",
                "occurred_at": f"2026-11-05T08:00:0{n}Z",
                "provider": "openai",
                "model": "gpt-5.1",
                "tokens": {
                    "input_uncached": 10 * n,
                    "cache_read": 0,
                    "cache_write": 0,
                    "output": n,
                },
            }
            for n in (1, 2)
        ]
        + [
            {
                "kind": "codex",
                "session_id": "batch-s1",
                "invocation_id": "bad",
                "occurred_at": "yesterday",
            }
        ],
    }
    first = await api.client.post("/api/v1/ingestion/batches", json=batch, headers=api.builder())
    assert (first.status_code, first.json()["counts"], first.json()["usage_recorded"]) == (
        200,
        {"accepted": 2, "duplicate": 0, "skipped": 1, "failed": 1},
        2,
    )
    assert first.json()["rejected"] == [{"section": "usage", "index": 2, "code": "invalid_item"}]
    second = await api.client.post("/api/v1/ingestion/batches", json=batch, headers=api.builder())
    assert (second.json()["counts"], second.json()["usage_recorded"]) == (
        {"accepted": 0, "duplicate": 2, "skipped": 1, "failed": 1},
        0,
    )
    other = await api.client.post("/api/v1/ingestion/batches", json=batch, headers=api.other())
    assert other.status_code == 404
    drifted = {
        **batch,
        "sessions": [],
        "usage": [{**batch["usage"][0], "prompt": "SYNTHETIC-PROMPT-ALPHA"}],
    }
    tolerated = await api.client.post(
        "/api/v1/ingestion/batches", json=drifted, headers=api.builder()
    )
    assert (tolerated.status_code, tolerated.json()["counts"]["duplicate"]) == (200, 1)
    assert "SYNTHETIC" not in tolerated.text
    assert "SYNTHETIC" not in await dump_tables(api.engine)
    unversioned = await api.client.post(
        "/api/v1/ingestion/batches", json={**batch, "schema_version": 2}, headers=api.builder()
    )
    assert unversioned.status_code == 422
    usage = (await api.client.get("/api/v1/ingestion/usage", headers=api.viewer())).json()["items"]
    assert [(i["invocation_id"], i["confirmed"]) for i in usage] == [
        ("call-1", True),
        ("call-2", True),
    ]


async def _attributions(engine: AsyncEngine) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT payload FROM event_outbox WHERE subject = 'events.usage.attributed.v1'"
                " ORDER BY created_at"
            )
        )
        return [dict(row.payload["data"]) for row in rows]


async def test_tools_summarize_activity_per_tool_and_tenant(api: Api) -> None:
    claude = await api.source("fixtures-claude-code", "claude_code")
    codex = await api.source("fixtures-codex", "codex")
    await api.imported(claude["id"])

    tools = await api.client.get("/api/v1/ingestion/tools", headers=api.viewer())
    assert tools.status_code == 200
    assert tools.json()["items"] == [
        {
            "kind": "claude_code",
            "agent_id": None,
            "sources": [{"id": claude["id"], "agent_id": None, "simulated": True}],
            "session_count": 2,
            "mapped_session_count": 0,
            "project_count": 2,
            "first_active_at": "2026-11-02T09:00:00Z",
            "last_active_at": "2026-11-03T14:20:04Z",
            "models": ["claude-haiku-4-5", "claude-sonnet-4-5"],
            "tokens": {
                "input_uncached": 40,
                "cache_read": 800,
                "cache_write": 620,
                "output": 201,
                "reasoning": None,
            },
        },
        {
            "kind": "codex",
            "agent_id": None,
            "sources": [{"id": codex["id"], "agent_id": None, "simulated": True}],
            "session_count": 0,
            "mapped_session_count": 0,
            "project_count": 0,
            "first_active_at": None,
            "last_active_at": None,
            "models": [],
            "tokens": NO_TOKENS,
        },
    ]
    other = await api.client.get("/api/v1/ingestion/tools", headers=api.other())
    assert other.json() == {"items": []}

    sessions = (await api.client.get("/api/v1/ingestion/sessions", headers=api.viewer())).json()
    tokens = {s["session_id"]: s["tokens"] for s in sessions["items"]}
    assert tokens == {
        SESSION_1: {
            "input_uncached": 20,
            "cache_read": 500,
            "cache_write": 620,
            "output": 137,
            "reasoning": None,
        },
        SESSION_2: {
            "input_uncached": 20,
            "cache_read": 300,
            "cache_write": 0,
            "output": 64,
            "reasoning": None,
        },
    }


async def test_mapping_changes_move_published_usage_to_the_sessions_agent(api: Api) -> None:
    claude = await api.source("fixtures-claude-code", "claude_code")
    await api.imported(claude["id"])
    assert await _attributions(api.engine) == []
    source_path = f"/api/v1/ingestion/sources/{claude['id']}"

    mapped = await api.client.patch(source_path, json={"agent_id": AGENT}, headers=api.admin())
    assert mapped.status_code == 200, mapped.text
    tool = (await api.client.get("/api/v1/ingestion/tools", headers=api.viewer())).json()["items"][
        0
    ]
    assert (tool["agent_id"], tool["mapped_session_count"], tool["sources"]) == (
        AGENT,
        2,
        [{"id": claude["id"], "agent_id": AGENT, "simulated": True}],
    )
    assert await _attributions(api.engine) == [
        {"source": "claude_code", "session_ids": [SESSION_1, SESSION_2], "agent_id": AGENT}
    ]
    usage = (await api.client.get("/api/v1/ingestion/usage", headers=api.viewer())).json()["items"]
    assert [item["source"]["agent_id"] for item in usage] == [AGENT, AGENT, AGENT, AGENT]

    again = await api.client.patch(source_path, json={"agent_id": AGENT}, headers=api.admin())
    assert again.status_code == 200
    assert len(await _attributions(api.engine)) == 1

    sessions = (await api.client.get("/api/v1/ingestion/sessions", headers=api.viewer())).json()
    second = next(s for s in sessions["items"] if s["session_id"] == SESSION_2)
    project = await api.client.put(
        f"/api/v1/ingestion/projects/{second['project_key']}/mapping",
        json={"agent_id": OTHER_AGENT},
        headers=api.admin(),
    )
    assert project.status_code == 200
    assert (await _attributions(api.engine))[1:] == [
        {"source": "claude_code", "session_ids": [SESSION_2], "agent_id": OTHER_AGENT}
    ]

    unmapped = await api.client.patch(source_path, json={"agent_id": None}, headers=api.admin())
    assert unmapped.status_code == 200
    assert (await _attributions(api.engine))[2:] == [
        {"source": "claude_code", "session_ids": [SESSION_1], "agent_id": None}
    ]
    usage = (await api.client.get("/api/v1/ingestion/usage", headers=api.viewer())).json()["items"]
    assert sorted(
        (item["source"]["session_id"], item["source"]["agent_id"] or "") for item in usage
    ) == [
        (SESSION_1, ""),
        (SESSION_1, ""),
        (SESSION_1, ""),
        (SESSION_2, OTHER_AGENT),
    ]


async def test_sessions_and_usage_name_who_they_were_imported_for(api: Api) -> None:
    source = await api.source("fixtures-claude-code", "claude_code")
    assert source["imported_by"] == ADA
    await api.imported(source["id"])
    everyone = (await api.client.get("/api/v1/ingestion/sessions", headers=api.viewer())).json()
    assert [item["imported_by"] for item in everyone["items"]] == [ADA, ADA]

    def mine(headers: dict[str, str]) -> Any:
        return api.client.get(
            "/api/v1/ingestion/sessions", params={"imported_by": "me"}, headers=headers
        )

    assert len((await mine(api.admin())).json()["items"]) == 2
    assert (await mine(api.viewer())).json()["items"] == []
    assert (await mine(api.other())).json()["items"] == []
    detail = await api.client.get(
        f"/api/v1/ingestion/sessions/{everyone['items'][0]['id']}", headers=api.viewer()
    )
    assert detail.json()["imported_by"] == ADA
    invalid = await api.client.get(
        "/api/v1/ingestion/sessions", params={"imported_by": GRACE}, headers=api.admin()
    )
    assert invalid.status_code == 422
    usage = (await api.client.get("/api/v1/ingestion/usage", headers=api.viewer())).json()
    assert {item["source"]["imported_by"] for item in usage["items"]} == {ADA}


async def test_session_projects_aggregate_before_paginating_and_follow_session_filters(
    api: Api,
) -> None:
    source = await api.source("fixtures-claude-code", "claude_code")
    await api.imported(source["id"])
    sessions = "/api/v1/ingestion/sessions"
    grouped = f"{sessions}/by-project"
    listed = (await api.client.get(sessions, headers=api.viewer())).json()["items"]
    key = next(s["project_key"] for s in listed if s["session_id"] == SESSION_1)
    async with api.engine.begin() as conn:
        await conn.execute(
            text("UPDATE sessions SET project_key = :key WHERE session_id = :session"),
            {"key": key, "session": SESSION_2},
        )
        await conn.execute(
            text("""
                INSERT INTO sessions (id, tenant_id, kind, session_id, first_source_id,
                                      started_at, revision)
                SELECT gen_random_uuid(), tenant_id, 'codex', 'no-project', first_source_id,
                       '2020-01-01T00:00:00Z', 1 FROM sessions WHERE session_id = :session
            """),
            {"session": SESSION_1},
        )
    renamed = await api.client.put(
        f"/api/v1/ingestion/projects/{key}/mapping",
        json={"alias": "Ledger bot"},
        headers=api.admin(),
    )
    assert renamed.status_code == 200
    first = await api.client.get(grouped, params={"limit": 1}, headers=api.viewer())
    assert first.status_code == 200, first.text
    assert first.json()["next_cursor"]
    [ledger] = first.json()["items"]
    assert (ledger["project_key"], ledger["label"], ledger["branch"], ledger["session_count"]) == (
        key,
        "Ledger bot",
        "main",
        2,
    )
    assert ledger["tokens"] == {
        "input_uncached": 40,
        "cache_read": 800,
        "cache_write": 620,
        "output": 201,
        "reasoning": None,
    }
    assert ledger["members"] == [{"kind": "claude_code", "session_ids": [SESSION_1, SESSION_2]}]
    assert ledger["last_activity_at"] == max(s["ended_at"] or s["started_at"] for s in listed)
    second = await api.client.get(
        grouped, params={"limit": 1, "cursor": first.json()["next_cursor"]}, headers=api.viewer()
    )
    assert second.status_code == 200, second.text
    [unknown] = second.json()["items"]
    assert (unknown["project_key"], unknown["label"], unknown["tokens"]) == (None, None, NO_TOKENS)
    assert unknown["members"] == [{"kind": "codex", "session_ids": ["no-project"]}]
    assert second.json()["next_cursor"] is None
    rows = await api.client.get(sessions, params={"project_key": "none"}, headers=api.viewer())
    assert [s["session_id"] for s in rows.json()["items"]] == ["no-project"]
    mine = {"imported_by": "me", "kind": "codex"}
    assert (await api.client.get(grouped, params=mine, headers=api.admin())).json()["items"] == [
        unknown
    ]
    assert (await api.client.get(grouped, params=mine, headers=api.viewer())).json()["items"] == []
    assert (await api.client.get(grouped, headers=api.other())).json()["items"] == []
    wrong_filter = await api.client.get(
        grouped,
        params={"kind": "codex", "cursor": first.json()["next_cursor"]},
        headers=api.viewer(),
    )
    assert wrong_filter.status_code == 400


async def test_project_detail_session_filter_and_partial_mapping_preserves_alias(api: Api) -> None:
    claude = await api.source("fixtures-claude-code", "claude_code")
    await api.imported(claude["id"])
    projects = (await api.client.get("/api/v1/ingestion/projects", headers=api.viewer())).json()[
        "items"
    ]
    ledger = next(p for p in projects if p["label"] == "ledger")
    key = ledger["project_key"]
    assert ledger["branch"] == "main"

    # Detail endpoint returns derived metadata, aggregates, models, tools, tokens, and session_ids.
    detail = await api.client.get(f"/api/v1/ingestion/projects/{key}", headers=api.viewer())
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert (body["label"], body["branch"], body["session_count"]) == ("ledger", "main", 1)
    assert body["first_seen_at"] is not None
    assert body["last_seen_at"] is not None
    assert len(body["session_ids"]) == 1
    assert body["tokens"]["output"] is not None

    # Tenant isolation: another tenant gets 404.
    assert (
        await api.client.get(f"/api/v1/ingestion/projects/{key}", headers=api.other())
    ).status_code == 404

    # Sessions filter by project_key returns only sessions for this project.
    filtered = (
        await api.client.get(
            "/api/v1/ingestion/sessions", params={"project_key": key}, headers=api.viewer()
        )
    ).json()["items"]
    assert [s["project_key"] for s in filtered] == [key]

    # Empty body is rejected.
    assert (
        await api.client.put(
            f"/api/v1/ingestion/projects/{key}/mapping", json={}, headers=api.admin()
        )
    ).status_code == 422

    # Set alias only -> agent_id remains None.
    aliased = await api.client.put(
        f"/api/v1/ingestion/projects/{key}/mapping",
        json={"alias": "Ledger service"},
        headers=api.admin(),
    )
    assert (aliased.status_code, aliased.json()["alias"], aliased.json()["agent_id"]) == (
        200,
        "Ledger service",
        None,
    )

    # Update agent_id only -> alias MUST be preserved (not cleared!).
    mapped = await api.client.put(
        f"/api/v1/ingestion/projects/{key}/mapping",
        json={"agent_id": AGENT},
        headers=api.admin(),
    )
    assert (mapped.status_code, mapped.json()["agent_id"], mapped.json()["alias"]) == (
        200,
        AGENT,
        "Ledger service",
    )

    # Clear alias explicitly -> agent_id MUST be preserved.
    cleared = await api.client.put(
        f"/api/v1/ingestion/projects/{key}/mapping",
        json={"alias": None},
        headers=api.admin(),
    )
    assert (cleared.status_code, cleared.json()["agent_id"], cleared.json()["alias"]) == (
        200,
        AGENT,
        None,
    )


ENTRA_TENANT = "7f3a2c1b-0000-4000-8000-000000000001"


def _id_token(claims: dict[str, str]) -> str:
    import base64

    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"e30.{payload}.sig"


async def test_microsoft_sign_in_picks_an_environment_and_syncs_with_refreshed_tokens(
    engine: AsyncEngine,
) -> None:
    from urllib.parse import parse_qs, urlsplit

    provider_calls: list[str] = []

    def provider(request: httpx.Request) -> httpx.Response:
        provider_calls.append(f"{request.method} {request.url.host}{request.url.path}")
        if request.method == "POST":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if form["grant_type"] == "authorization_code":
                if form["code"] != "good-code":
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(
                    200,
                    json={
                        "access_token": "disco-token",
                        "refresh_token": "refresh-1",
                        "id_token": _id_token(
                            {"tid": ENTRA_TENANT, "preferred_username": "ada@contoso.com"}
                        ),
                    },
                )
            assert form["refresh_token"] in ("refresh-1", "refresh-2")
            resource = form["scope"].split("/user_impersonation")[0]
            return httpx.Response(
                200, json={"access_token": f"token-for:{resource}", "refresh_token": "refresh-2"}
            )
        if request.url.host == "globaldisco.crm.dynamics.com":
            assert request.headers["Authorization"] == (
                "Bearer token-for:https://globaldisco.crm.dynamics.com"
            )
            return httpx.Response(
                200,
                json={
                    "value": [
                        {"Url": "https://contoso.crm4.dynamics.com", "FriendlyName": "Contoso"}
                    ]
                },
            )
        assert request.headers["Authorization"] == (
            "Bearer token-for:https://contoso.crm4.dynamics.com"
        )
        return httpx.Response(200, json={"value": [{"botid": "bot-1", "name": "Support"}]})

    platform = Platform()
    http = platform.http()
    provider_http = httpx.AsyncClient(transport=httpx.MockTransport(provider))
    providers = OAuthProviders(
        provider_http,
        "https://agents.example.com",
        {"copilot_studio": OAuthClient("ms-client", "ms-secret")},
    )
    services = Services(
        engine=engine,
        auth=platform.auth(http),
        cursors=CursorCodec(derive_key("s" * 32, "ingestion-cursor-v1")),
        roots={},
        credentials=CONNECTION_SECRETS,
        providers=providers,
    )
    app = create_app(load_settings({}), services)
    builder = platform.user(GRACE, NORTHWIND, "builder")
    other_user = platform.user(ADA, NORTHWIND, "admin")
    other_tenant = platform.user(MAYA, CONTOSO, "admin")
    base = "/api/v1/ingestion/connections"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://ingestion"
    ) as client:
        kinds = await client.get("/api/v1/ingestion/connection-providers", headers=builder)
        assert kinds.json()["items"] == [
            {"kind": "github_copilot", "sign_in": "needs_setup"},
            {"kind": "openai", "sign_in": "unsupported"},
            {"kind": "anthropic", "sign_in": "unsupported"},
            {"kind": "copilot_studio", "sign_in": "available"},
        ]
        refused = await client.post(
            f"{base}/sign-in", json={"kind": "github_copilot"}, headers=builder
        )
        assert refused.status_code == 409
        assert "administrator setup" in refused.json()["error"]["message"]

        started = await client.post(
            f"{base}/sign-in", json={"kind": "copilot_studio"}, headers=builder
        )
        assert started.status_code == 200, started.text
        url = urlsplit(started.json()["authorization_url"])
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        assert query["redirect_uri"] == "https://agents.example.com/ingestion/connections/callback"
        state = query["state"]

        complete = f"{base}/sign-in/complete"
        for headers in (other_user, other_tenant):
            stolen = await client.post(
                complete, json={"state": state, "code": "good-code"}, headers=headers
            )
            assert stolen.status_code == 400
        rejected = await client.post(
            complete, json={"state": state, "code": "bad-code"}, headers=builder
        )
        assert rejected.status_code == 400
        created = await client.post(
            complete, json={"state": state, "code": "good-code"}, headers=builder
        )
        assert created.status_code == 201, created.text
        assert "refresh-1" not in created.text and "disco-token" not in created.text
        connection = created.json()
        assert {k: connection[k] for k in ("name", "sign_in", "account", "needs_scope")} == {
            "name": "Copilot Studio (ada@contoso.com)",
            "sign_in": True,
            "account": "ada@contoso.com",
            "needs_scope": True,
        }
        scopes_url = f"{base}/{connection['id']}/scopes"
        assert (await client.get(scopes_url, headers=other_tenant)).status_code == 404
        scopes = await client.get(scopes_url, headers=builder)
        assert scopes.json() == {
            "items": [
                {
                    "value": "https://contoso.crm4.dynamics.com",
                    "label": "Contoso",
                    "description": "https://contoso.crm4.dynamics.com",
                }
            ]
        }
        scope_url = f"{base}/{connection['id']}/scope"
        wrong = await client.put(
            scope_url, json={"value": "https://other.crm.dynamics.com"}, headers=builder
        )
        assert wrong.status_code == 422
        chosen = await client.put(
            scope_url, json={"value": "https://contoso.crm4.dynamics.com"}, headers=builder
        )
        assert chosen.status_code == 200, chosen.text
        assert (chosen.json()["name"], chosen.json()["needs_scope"]) == (
            "Copilot Studio (Contoso)",
            False,
        )
        again = await client.put(
            scope_url, json={"value": "https://contoso.crm4.dynamics.com"}, headers=builder
        )
        assert again.status_code == 409

        async with engine.connect() as conn:
            sealed = await conn.scalar(text("SELECT credential FROM remote_connections"))
        assert b"refresh" not in sealed

        async with platform.http() as auth_http:
            entitlements = platform.auth(auth_http).entitlements
            assert entitlements is not None
            poller = RemotePoller(
                engine, CONNECTION_SECRETS, connectors(provider_http), entitlements, providers
            )
            assert await poller.run_once() == UUID(connection["id"])
        synced = (await client.get(base, headers=builder)).json()["items"][0]
        assert (synced["failure"], [a["external_id"] for a in synced["agents"]]) == (
            None,
            ["bot-1"],
        )
        async with engine.connect() as conn:
            stored = await conn.scalar(text("SELECT credential FROM remote_connections"))
        opened = json.loads(CONNECTION_SECRETS.open(NORTHWIND, UUID(connection["id"]), stored))
        assert opened == {"refresh_token": "refresh-2", "tenant": ENTRA_TENANT}
    assert provider_calls[-2:] == [
        f"POST login.microsoftonline.com/{ENTRA_TENANT}/oauth2/v2.0/token",
        "GET contoso.crm4.dynamics.com/api/data/v9.2/bots",
    ]
    await provider_http.aclose()
    await http.aclose()
