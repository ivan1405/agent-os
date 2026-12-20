"""Organization-only OpenAI and GitHub Copilot usage, without user or prompt data."""

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import httpx

from agentos_ingestion.application.remote_ports import RemoteConnector, RemoteReport

MAX_BYTES = 8 * 1024 * 1024
MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,159}")


class ReportError(ValueError):
    pass


def obj(value: object) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ReportError("Invalid report object")
    return value


def items(value: object) -> list[Any]:
    if not isinstance(value, list):
        raise ReportError("Invalid report list")
    return value


def count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise ReportError("Invalid report count")
    return value


def day(value: str) -> date:
    return date.fromisoformat(value)


def model_names(values: list[object]) -> tuple[str, ...]:
    # Fine-tuned model IDs can contain customer-selected names and organization IDs.
    return tuple(
        sorted(
            {
                value
                for value in values
                if isinstance(value, str) and not value.startswith("ft:") and MODEL.fullmatch(value)
            }
        )[:100]
    )


class HttpReports:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http

    async def read(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str | int] | None = None,
    ) -> bytes:
        data = bytearray()
        async with self.http.stream(
            "GET", url, headers=headers, params=params, follow_redirects=False
        ) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes(chunk_size=65536):
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise ReportError("Report exceeds size limit")
        return bytes(data)


class OpenAIReports(HttpReports):
    async def _results(
        self, resource: str, token: str, start: date, end: date
    ) -> AsyncIterator[dict[str, Any]]:
        params: dict[str, int | str] = {
            "start_time": int(datetime.combine(start, time.min, UTC).timestamp()),
            "end_time": int(datetime.combine(end, time.min, UTC).timestamp()),
            "bucket_width": "1d",
            "limit": 28,
        }
        if resource == "usage/completions":
            params["group_by"] = "model"
        headers = {"Authorization": f"Bearer {token}"}
        pages: set[str] = set()
        for _ in range(50):
            raw = await self.read(
                f"https://api.openai.com/v1/organization/{resource}", headers, params
            )
            page = obj(json.loads(raw, parse_float=Decimal))
            for bucket in items(page.get("data")):
                for row in items(obj(bucket).get("results")):
                    yield obj(row)
            if page.get("has_more") is False:
                return
            next_page = page.get("next_page")
            if not isinstance(next_page, str) or not next_page or next_page in pages:
                raise ReportError("Invalid report pagination")
            pages.add(next_page)
            params["page"] = next_page
        raise ReportError("Report exceeds page limit")

    async def discover(self, token: str, organization: str | None, now: datetime) -> RemoteReport:
        end = now.date()
        start = end - timedelta(days=28)
        inputs = outputs = requests = 0
        models: list[object] = []
        async for row in self._results("usage/completions", token, start, end):
            inputs += count(row.get("input_tokens"))
            outputs += count(row.get("output_tokens"))
            requests += count(row.get("num_model_requests"))
            models.append(row.get("model"))
        usd = Decimal(0)
        async for row in self._results("costs", token, start, end):
            amount = obj(row.get("amount"))
            value = amount.get("value")
            if (
                amount.get("currency") not in ("usd", "USD")
                or not isinstance(value, (int, Decimal))
                or isinstance(value, bool)
            ):
                raise ReportError("Invalid report currency or amount")
            decimal = Decimal(value)
            exponent = decimal.as_tuple().exponent
            if not isinstance(exponent, int) or abs(decimal) > 10**15 or exponent < -30:
                raise ReportError("Invalid report amount")
            usd += decimal
        return RemoteReport(
            start, end - timedelta(days=1), model_names(models), inputs, outputs, requests, usd=usd
        )


def _github_download_url(value: object) -> str:
    if not isinstance(value, str):
        raise ReportError("Invalid report URL")
    url = httpx.URL(value)
    host = url.host
    if (
        url.scheme != "https"
        or url.port not in (None, 443)
        or url.userinfo
        or not (host.endswith(".blob.core.windows.net") or host.endswith(".githubusercontent.com"))
    ):
        raise ReportError("Unrecognized GitHub report host")
    return str(url)


class GitHubReports(HttpReports):
    async def discover(self, token: str, organization: str | None, now: datetime) -> RemoteReport:
        if not organization or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", organization):
            raise ReportError("GitHub organization is required")
        endpoint = f"https://api.github.com/orgs/{organization}/copilot/metrics/reports"
        manifest = obj(
            json.loads(
                await self.read(
                    f"{endpoint}/organization-28-day/latest",
                    {
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                    },
                )
            )
        )
        start = day(manifest["report_start_day"])
        end = day(manifest["report_end_day"])
        links = items(manifest.get("download_links"))
        if end < start or not 1 <= len(links) <= 16:
            raise ReportError("Invalid report manifest")
        models: list[object] = []
        activity: dict[date, int] = {}
        for link in links:
            # The signed URL is already authorized; never forward the GitHub token.
            report = await self.read(_github_download_url(link))
            for line in report.splitlines():
                if not line.strip():
                    continue
                for value in items(obj(json.loads(line)).get("day_totals")):
                    row = obj(value)
                    observed = day(row["day"])
                    if start <= observed <= end:
                        activity[observed] = count(row.get("daily_active_users"))
                        models.extend(
                            obj(entry).get("model")
                            for entry in items(row.get("totals_by_model_feature", []))
                        )
        return RemoteReport(start, end, model_names(models), active_users=activity.get(end))


def connectors(http: httpx.AsyncClient) -> dict[str, RemoteConnector]:
    return {"github_copilot": GitHubReports(http), "openai": OpenAIReports(http)}
