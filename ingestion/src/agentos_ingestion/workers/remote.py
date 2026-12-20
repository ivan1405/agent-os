"""Claim one due connection, recheck entitlements, then refresh its aggregate snapshot."""

import asyncio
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
from agentos_ingestion.application.remote_ports import RemoteConnector

_log = logging.getLogger("agentos.ingestion.remote")


class Entitlements(Protocol):
    async def require(self, tenant_id: UUID, entitlement: str) -> None: ...


class RemotePoller:
    def __init__(
        self,
        engine: AsyncEngine,
        credentials: ConnectionSecrets,
        connectors: Mapping[str, RemoteConnector],
        entitlements: Entitlements,
    ) -> None:
        self.engine = engine
        self.credentials = credentials
        self.connectors = connectors
        self.entitlements = entitlements

    async def run_once(self) -> UUID | None:
        now = datetime.now(UTC)
        async with self.engine.begin() as conn:
            claimed = await remote_connections.claim(conn, now)
        if claimed is None:
            return None
        row, lease = claimed
        tenant: UUID = row.tenant_id
        source: UUID = row.source_id
        report = None
        failure = None
        try:
            await self.entitlements.require(tenant, "ingestion")
            token = self.credentials.open(tenant, source, row.credential)
            async with asyncio.timeout(90):
                snapshot = await self.connectors[row.kind].discover(token, row.organization, now)
            report = snapshot.checkpoint()
        except ApiError as exc:
            failure = "not_licensed" if exc.status == 403 else "provider_unavailable"
        except InvalidTag:
            failure = "invalid_credentials"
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
            await remote_connections.finish(conn, tenant, source, lease, failure, report)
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
