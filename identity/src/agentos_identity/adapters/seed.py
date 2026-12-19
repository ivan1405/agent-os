"""Development seed from contracts/auth/dev-accounts.json. Never runs outside development.

By default only the developer and their own Local tenant (`workspace`) are seeded; the synthetic
tenants and users the test suites sign in as need `samples` (AGENTOS_SAMPLE_DATA=on).
"""

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from uuid import UUID, uuid5

from agentos_identity.adapters.passwords import Passwords
from agentos_identity.adapters.store import IdentityStore
from agentos_identity.domain.models import ROLES, Role

_log = logging.getLogger("agentos.identity.seed")


@dataclass(frozen=True)
class SeedResult:
    tenants: int
    users_created: int
    memberships_created: int


class SeedRefusedError(RuntimeError):
    pass


@dataclass(frozen=True)
class Developer:
    """The person running the stack (AGENTOS_DEV_USER_EMAIL and _NAME), seeded with the
    development password as an admin of exactly `tenants` (AGENTOS_DEV_USER_TENANTS: the tenant
    their local sessions are imported into), so sign-in lands there. Empty means every seeded
    tenant."""

    email: str
    name: str
    tenants: tuple[UUID, ...] = ()


# Fixed namespace so the developer keeps the same user id across resets.
_DEVELOPER_IDS = UUID("5d1e7c42-8b0a-4f6e-9c3d-2a7b4e6f8a10")


async def seed_dev_accounts(
    store: IdentityStore,
    path: Path,
    passwords: Passwords,
    *,
    env: str,
    samples: bool = False,
    developer: Developer | None = None,
) -> SeedResult:
    if env != "development":
        raise SeedRefusedError("development accounts are only seeded when AGENTOS_ENV=development")
    document = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    password = str(document["password"])
    synthetic = [UUID(item["id"]) for item in document["tenants"]]
    seeded = [
        *([document["workspace"]] if developer is not None else []),
        *(document["tenants"] if samples else []),
    ]
    tenant_ids = {item["slug"]: UUID(item["id"]) for item in seeded}
    users_created = memberships_created = 0
    if developer is None and not samples:
        _log.warning("no development account seeded; set AGENTOS_DEV_USER_EMAIL")
    async with store.transaction() as tx:
        for item in seeded:
            await tx.upsert_tenant(UUID(item["id"]), item["slug"], item["name"])
        for item in document["users"] if samples else []:
            user_id = UUID(item["id"])
            email = str(item["email"]).strip().lower()
            if not await tx.existing_user_ids([user_id], [email]):
                created = await tx.insert_user_if_missing(
                    user_id=user_id,
                    email=email,
                    name=item["name"],
                    password_hash=await passwords.hash_async(password),
                    platform_operator=bool(item.get("platform_operator", False)),
                )
                users_created += int(created)
            for membership in item.get("memberships", []):
                role = membership["role"]
                if role not in ROLES:
                    raise ValueError("unknown role in development accounts")
                memberships_created += int(
                    await tx.add_membership_if_missing(
                        tenant_ids[membership["tenant"]], user_id, cast(Role, role)
                    )
                )
        if developer is not None:
            email = developer.email.strip().lower()
            local, at, domain = email.partition("@")
            if not (local and at and domain) or any(c.isspace() for c in email):
                raise ValueError("AGENTOS_DEV_USER_EMAIL is not an email address")
            existing = await tx.user_by_email(email)
            user_id = existing.id if existing else uuid5(_DEVELOPER_IDS, email)
            if existing is None:
                users_created += int(
                    await tx.insert_user_if_missing(
                        user_id=user_id,
                        email=email,
                        name=developer.name.strip() or local,
                        password_hash=await passwords.hash_async(password),
                        platform_operator=False,
                    )
                )
            development = set(tenant_ids.values())
            wanted = set(developer.tenants) or development
            if not wanted <= development:
                raise ValueError(
                    "AGENTOS_DEV_USER_TENANTS names a tenant that is not seeded "
                    "(the synthetic tenants need AGENTOS_SAMPLE_DATA=on)"
                )
            # Also leaves synthetic tenants a stack seeded with samples before.
            for tenant_id in sorted(development | set(synthetic), key=str):
                if tenant_id in wanted:
                    memberships_created += int(
                        await tx.add_membership_if_missing(tenant_id, user_id, "admin")
                    )
                else:
                    await tx.remove_membership_if_present(tenant_id, user_id)
    result = SeedResult(len(tenant_ids), users_created, memberships_created)
    _log.info("development accounts seeded", extra={"fields": result.__dict__})
    return result
