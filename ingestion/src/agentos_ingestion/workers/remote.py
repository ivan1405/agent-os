"""Claim one due connection, recheck entitlements, then refresh its agent inventory."""

import asyncio
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

import httpx
from agentos_service_kit import ApiError
from cryptography.exceptions import InvalidTag
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_ingestion.adapters import remote_connections
from agentos_ingestion.adapters.connection_secrets import ConnectionSecrets
from agentos_ingestion.connectors.oauth import (
    OAuthProviders,
    ReauthorizationRequired,
    SignInUnavailable,
)
from agentos_ingestion.connectors.remote import Fetch

_log = logging.getLogger("agentos.ingestion.remote")


class Entitlements(Protocol):
    async def require(self, tenant_id: UUID, entitlement: str) -> None: ...


class RemotePoller:
    def __init__(
        self,
        engine: AsyncEngine,
        credentials: ConnectionSecrets,
        connectors: Mapping[str, Fetch],
        entitlements: Entitlements,
        providers: OAuthProviders | None = None,
    ) -> None:
        self.engine = engine
        self.credentials = credentials
        self.connectors = connectors
        self.entitlements = entitlements
        self.providers = providers

    async def run_once(self) -> UUID | None:
        now = datetime.now(UTC)
        async with self.engine.begin() as conn:
            claimed = await remote_connections.claim(conn, now)
        if claimed is None:
            return None
        row, lease = claimed
        tenant: UUID = row.tenant_id
        source: UUID = row.source_id
        inventory = None
        failure = None
        rotated: bytes | None = None
        settings: dict[str, str] = row.settings or {}
        try:
            await self.entitlements.require(tenant, "ingestion")
            token = self.credentials.open(tenant, source, row.credential)
            async with asyncio.timeout(90):
                if remote_connections.signed_in(settings):
                    if self.providers is None:
                        raise SignInUnavailable(row.kind)
                    token, updated = await self.providers.access_token(
                        row.kind, json.loads(token), settings.get("environment_url")
                    )
                    if updated is not None:
                        rotated = self.credentials.seal(tenant, source, json.dumps(updated))
                inventory = await self.connectors[row.kind](
                    token, row.organization, row.settings or {}
                )
        except ApiError as exc:
            failure = "not_licensed" if exc.status == 403 else "provider_unavailable"
        except (InvalidTag, ReauthorizationRequired):
            failure = "invalid_credentials"
        except SignInUnavailable:
            failure = "sign_in_unavailable"
        except httpx.HTTPStatusError as exc:
            failure = (
                "invalid_credentials"
                if exc.response.status_code in (401, 403)
                else "provider_unavailable"
            )
        except (httpx.HTTPError, TimeoutError):
            failure = "provider_unavailable"
        except (ValueError, TypeError, KeyError, ArithmeticError):
            failure = "invalid_report"
        async with self.engine.begin() as conn:
            await remote_connections.finish(
                conn, tenant, source, lease, failure, inventory, rotated
            )
        return source

    async def run(self, stop: asyncio.Event, poll_seconds: float) -> None:
        while not stop.is_set():
            try:
                processed = await self.run_once()
            except Exception as exc:
                _log.warning(
                    "remote sync iteration failed",
                    extra={
                        "fields": {
                            "error_type": type(exc).__name__,
                        }
                    },
                )
                processed = None
            if processed is None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=poll_seconds)
                except TimeoutError:
                    pass
