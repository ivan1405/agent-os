"""Development seed from contracts/auth/dev-accounts.json. Never runs outside development."""

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import cast
from uuid import UUID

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


async def seed_dev_accounts(
    store: IdentityStore, path: Path, passwords: Passwords, *, env: str
) -> SeedResult:
    if env != "development":
        raise SeedRefusedError("development accounts are only seeded when AGENTOS_ENV=development")
    document = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    password = str(document["password"])
    tenant_ids = {item["slug"]: UUID(item["id"]) for item in document["tenants"]}
    users_created = memberships_created = 0
    async with store.transaction() as tx:
        for item in document["tenants"]:
            await tx.upsert_tenant(UUID(item["id"]), item["slug"], item["name"])
        for item in document["users"]:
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
    result = SeedResult(len(tenant_ids), users_created, memberships_created)
    _log.info("development accounts seeded", extra={"fields": result.__dict__})
    return result
