from typing import Any

import httpx

DECEMBER = {"from": "2026-12-01T00:00:00Z", "until": "2027-01-01T00:00:00Z"}
STANDARD_RATES = {"input_uncached": "2", "output": "8"}
SONNET_V1 = "anthropic/claude-sonnet-4@2026-01-01#r1"


async def create_price(
    api: httpx.AsyncClient,
    headers: dict[str, str],
    rates: dict[str, str] | None = None,
    *,
    effective_from: str = "2026-01-01T00:00:00Z",
    model: str = "claude-sonnet-4",
) -> dict[str, Any]:
    response = await api.post(
        "/api/v1/finops/price-versions",
        headers=headers,
        json={
            "provider": "anthropic",
            "model": model,
            "effective_from": effective_from,
            "rates": rates or STANDARD_RATES,
        },
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def get_json(
    api: httpx.AsyncClient, path: str, headers: dict[str, str], **params: Any
) -> dict[str, Any]:
    response = await api.get(f"/api/v1/finops{path}", headers=headers, params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def december_summary(api: httpx.AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    return await get_json(api, "/summary", headers, **DECEMBER)
