from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from cryptography.exceptions import InvalidTag

from agentos_ingestion.adapters.connection_secrets import ConnectionSecrets
from agentos_ingestion.connectors.remote import GitHubReports, OpenAIReports, ReportError

NOW = datetime(2026, 12, 20, tzinfo=UTC)
FAKE_TOKEN = "test-credential"


async def test_openai_counts_all_pages_and_sums_decimal_costs() -> None:
    seen: list[str | None] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.openai.com"
        assert request.headers["Authorization"] == "Bearer test-credential"
        assert request.url.params["start_time"] == "1795305600"
        assert request.url.params["end_time"] == "1797724800"
        if request.url.path == "/v1/organization/costs":
            return httpx.Response(
                200,
                content=b"""{
                "has_more": false, "data": [{"results": [
                    {"amount": {"value": 0.1, "currency": "usd"}},
                    {"amount": {"value": 0.2, "currency": "usd"}}
                ]}]
            }""",
            )
        assert request.url.path == "/v1/organization/usage/completions"
        assert request.url.params["group_by"] == "model"
        page = request.url.params.get("page")
        seen.append(page)
        return httpx.Response(
            200,
            json={
                "has_more": page is None,
                "next_page": "page-2" if page is None else None,
                "data": [
                    {
                        "results": [
                            {
                                "input_tokens": 120,
                                "output_tokens": 15,
                                "num_model_requests": 2,
                                "model": "gpt-4.1" if page is None else "ft:gpt-4.1:customer",
                            }
                        ]
                    }
                ],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        report = await OpenAIReports(client).discover(FAKE_TOKEN, None, NOW)
    assert seen == [None, "page-2"]
    assert report.checkpoint() == {
        "start_day": "2026-11-22",
        "end_day": "2026-12-19",
        "models": ["gpt-4.1"],
        "input_tokens": 240,
        "output_tokens": 30,
        "requests": 4,
        "active_users": None,
        "usd_amount": "0.3",
    }


async def test_github_imports_organization_report_without_sending_token_to_storage() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            assert (
                request.url.path
                == "/orgs/my-org/copilot/metrics/reports/organization-28-day/latest"
            )
            assert request.headers["Authorization"] == "Bearer test-credential"
            return httpx.Response(
                200,
                json={
                    "report_start_day": "2026-11-21",
                    "report_end_day": "2026-12-18",
                    "download_links": [
                        "https://reports.blob.core.windows.net/report.ndjson?sig=test-signature"
                    ],
                },
            )
        assert request.url.host == "reports.blob.core.windows.net"
        assert "Authorization" not in request.headers
        return httpx.Response(
            200,
            json={
                "day_totals": [
                    {
                        "day": "2026-12-17",
                        "daily_active_users": 19,
                        "totals_by_model_feature": [{"model": "gpt-4.1"}],
                    },
                    {
                        "day": "2026-12-18",
                        "daily_active_users": 9,
                        "totals_by_model_feature": [{"model": "claude-sonnet-4.5"}],
                        "totals_by_custom_agent": [{"custom_agent_name": "internal-agent"}],
                    },
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        report = await GitHubReports(client).discover(FAKE_TOKEN, "my-org", NOW)
    assert report.checkpoint() == {
        "start_day": "2026-11-21",
        "end_day": "2026-12-18",
        "models": ["claude-sonnet-4.5", "gpt-4.1"],
        "active_users": 9,
        "input_tokens": None,
        "output_tokens": None,
        "requests": None,
        "usd_amount": None,
    }


async def test_github_does_not_follow_unrecognized_download_hosts() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.github.com"
        return httpx.Response(
            200,
            json={
                "report_start_day": "2026-12-01",
                "report_end_day": "2026-12-19",
                "download_links": ["https://reports.blob.core.windows.net.internal.invalid/file"],
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(ReportError, match="Unrecognized GitHub report host"):
            await GitHubReports(client).discover(FAKE_TOKEN, "my-org", NOW)


def test_connection_ciphertext_is_randomized_and_tenant_and_source_bound() -> None:
    cipher = ConnectionSecrets("test-service-key")
    tenant, source = uuid4(), uuid4()
    first = cipher.seal(tenant, source, FAKE_TOKEN)
    assert first != cipher.seal(tenant, source, FAKE_TOKEN)
    assert FAKE_TOKEN.encode() not in first
    assert cipher.open(tenant, source, first) == FAKE_TOKEN
    with pytest.raises(InvalidTag):
        cipher.open(uuid4(), source, first)
    with pytest.raises(InvalidTag):
        cipher.open(tenant, uuid4(), first)
