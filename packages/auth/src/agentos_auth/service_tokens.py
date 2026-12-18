import asyncio
import time

import httpx


class ServiceTokenProvider:
    """Obtains and caches this service's identity-issued token for calls to other services."""

    def __init__(
        self, identity_url: str, service_id: str, secret: str, http: httpx.AsyncClient
    ) -> None:
        self._url = f"{identity_url.rstrip('/')}/internal/v1/service-tokens"
        self._service_id = service_id
        self._secret = secret
        self._http = http
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()

    async def token(self) -> str:
        if self._token and time.monotonic() < self._expires_at:
            return self._token
        async with self._lock:
            if self._token and time.monotonic() < self._expires_at:
                return self._token
            response = await self._http.post(
                self._url,
                json={"service_id": self._service_id, "secret": self._secret},
                timeout=3.0,
            )
            response.raise_for_status()
            body = response.json()
            self._token = str(body["access_token"])
            self._expires_at = time.monotonic() + max(int(body["expires_in"]) - 60, 5)
            return self._token

    async def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {await self.token()}"}
