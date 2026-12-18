"""Journeys through the gateway: sign in as a dev account and call operations by operationId.

Operations are resolved from the reviewed contract in contracts/http/<module>/v1/openapi.yaml, so a
journey breaks loudly when a contract renames or removes an operation it depends on.
"""

import time
import uuid
from collections.abc import Callable
from functools import cache
from typing import Any

import httpx

from agentos_tests import openapi
from agentos_tests.repo import dev_accounts, module_contract

CORE = ("api-gateway", "identity", "licensing", "registry")
ADA = "ada@northwind.example"  # northwind admin
GRACE = "grace@northwind.example"  # northwind builder
ALAN = "alan@northwind.example"  # northwind viewer
MAYA = "maya@contoso.example"  # contoso admin
OMAR = "omar@contoso.example"  # contoso builder
OPERATOR = "operator@agentos.example"  # platform operator, no tenant data rights
# Identity's sign-in operation; identity's contract (workstream A) is not on integration yet.
SIGN_IN = ("identity", "signIn")


def user_id(email: str) -> str:
    return next(str(user["id"]) for user in dev_accounts()["users"] if user["email"] == email)


def tenant_id(slug: str) -> str:
    return next(str(tenant["id"]) for tenant in dev_accounts()["tenants"] if tenant["slug"] == slug)


def unique(label: str) -> str:
    return f"{label} {uuid.uuid4().hex[:8]}"


@cache
def operation(module: str, operation_id: str) -> tuple[str, str]:
    spec = openapi.load(module_contract(module))
    for path, item in spec["paths"].items():
        for method, op in item.items():
            if isinstance(op, dict) and op.get("operationId") == operation_id:
                return method.upper(), str(path)
    raise LookupError(
        f"contracts/http/{module}/v1/openapi.yaml has no operationId {operation_id!r}; "
        "align the journey in tests/ with the reviewed contract"
    )


class Client:
    """One signed-in user (cookies and bearer token), talking only to the gateway."""

    def __init__(self, base_url: str) -> None:
        self.http = httpx.Client(base_url=base_url, timeout=30.0)
        self.email = ""

    def call(
        self,
        module: str,
        operation_id: str,
        *,
        path: dict[str, Any] | None = None,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        method, template = operation(module, operation_id)
        headers = {
            **(
                {"Idempotency-Key": str(uuid.uuid4())} if method in ("POST", "PUT", "PATCH") else {}
            ),
            **(headers or {}),
        }
        return self.http.request(
            method, template.format(**(path or {})), json=json, params=params, headers=headers
        )

    def get(self, url: str, **params: Any) -> httpx.Response:
        return self.http.get(url, params=params)

    def sign_in(self, email: str) -> "Client":
        method, template = operation(*SIGN_IN)
        response = self.http.request(
            method, template, json={"email": email, "password": dev_accounts()["password"]}
        )
        body = expect(response, 200)
        if isinstance(body, dict) and body.get("access_token"):
            self.http.headers["Authorization"] = f"Bearer {body['access_token']}"
        self.email = email
        return self

    @property
    def bearer(self) -> str:
        token = self.http.headers.get("Authorization", "").removeprefix("Bearer ")
        return token or str(self.http.cookies.get("agentos_at") or "")

    def close(self) -> None:
        self.http.close()


def expect(response: httpx.Response, status: int) -> Any:
    assert response.status_code == status, (
        f"{response.request.method} {response.request.url.path}: expected {status}, "
        f"got {response.status_code}: {response.text[:500]}"
    )
    return response.json() if response.content else None


def error(response: httpx.Response) -> tuple[int, str]:
    """(status, error.code) of a common error envelope."""
    body = response.json() if response.content else {}
    return response.status_code, str((body.get("error") or {}).get("code"))


def eventually[T](probe: Callable[[], T | None], within: float = 60.0, every: float = 0.5) -> T:
    """Poll until `probe` returns a value (eventual consistency across services)."""
    deadline = time.monotonic() + within
    while True:
        value = probe()
        if value is not None:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"no result within {within}s")
        time.sleep(every)


def issues(response: httpx.Response) -> list[str]:
    """Safe reason codes in `error.details[].issue`."""
    body = response.json() if response.content else {}
    return [str(detail.get("issue")) for detail in (body.get("error") or {}).get("details") or []]
