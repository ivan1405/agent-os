"""HTTP plumbing shared by the live adapters. Provider messages are never kept or logged."""

import re
from typing import Any

import httpx

from agentos_model_gateway.domain.models import ErrorKind, Outcome, ProviderError

_SAFE_CODE = re.compile(r"^[a-z0-9_.-]{1,64}$")


async def post_json(
    http: httpx.AsyncClient,
    provider: str,
    url: str,
    *,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout_seconds: float,
) -> httpx.Response:
    """POST once. Failures before the request is sent are `not_processed`; later ones `unknown`."""
    try:
        return await http.post(url, json=body, headers=headers, timeout=timeout_seconds)
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise ProviderError(ErrorKind.CONNECTION, Outcome.NOT_PROCESSED, provider) from exc
    except httpx.TimeoutException as exc:
        raise ProviderError(ErrorKind.TIMEOUT, Outcome.UNKNOWN, provider) from exc
    except httpx.HTTPError as exc:
        raise ProviderError(ErrorKind.CONNECTION, Outcome.UNKNOWN, provider) from exc


def json_object(response: httpx.Response, provider: str, request_id: str | None) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ProviderError(
            ErrorKind.INVALID_RESPONSE,
            Outcome.UNKNOWN,
            provider,
            provider_status=response.status_code,
            provider_request_id=request_id,
        )
    return data


def error_object(response: httpx.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError:
        return {}
    error = data.get("error") if isinstance(data, dict) else None
    return error if isinstance(error, dict) else {}


def safe_code(value: object) -> str | None:
    return value if isinstance(value, str) and _SAFE_CODE.match(value) else None


def retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    try:
        return max(float(value), 0.0) if value is not None else None
    except ValueError:
        return None


def known(mapping: object, key: str) -> int | None:
    """A reported token count, or None when the provider did not report it (never 0)."""
    value = mapping.get(key) if isinstance(mapping, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def count(mapping: object, key: str) -> int:
    value = mapping.get(key) if isinstance(mapping, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0
