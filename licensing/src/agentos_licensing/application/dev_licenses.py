"""Development default: every licensable module for every development tenant."""

import logging
from collections.abc import Sequence
from uuid import UUID

from agentos_licensing.application.service import LicensingService
from agentos_licensing.domain.models import Grant

DEV_LICENSES_ACTOR = "system:dev-licenses"
DEV_LICENSES_REASON = "Development default: every module licensed"
_log = logging.getLogger("agentos.licensing.dev_licenses")


class DevLicensesRefusedError(RuntimeError):
    pass


async def grant_dev_licenses(
    service: LicensingService, tenant_ids: Sequence[UUID], *, env: str
) -> list[Grant]:
    """Only in development. Creates the grants that are missing; never reactivates a grant an
    operator suspended or revoked."""
    if env != "development":
        raise DevLicensesRefusedError(
            "development licences are only granted when AGENTOS_ENV=development"
        )
    created = await service.grant_missing(DEV_LICENSES_ACTOR, tenant_ids, DEV_LICENSES_REASON)
    _log.info(
        "development licences granted",
        extra={"fields": {"tenants": len(tenant_ids), "grants_created": len(created)}},
    )
    return created
