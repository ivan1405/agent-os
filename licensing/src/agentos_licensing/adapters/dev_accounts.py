"""Tenant ids from contracts/auth/dev-accounts.json, copied into the image at build time."""

import json
from pathlib import Path
from uuid import UUID


def dev_tenant_ids(path: Path) -> list[UUID]:
    document = json.loads(path.read_text(encoding="utf-8"))
    return [UUID(item["id"]) for item in document["tenants"]]
