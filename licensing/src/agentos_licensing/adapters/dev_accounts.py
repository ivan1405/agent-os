"""Development tenant ids from contracts/auth/dev-accounts.json, copied into the image at build."""

import json
from pathlib import Path
from uuid import UUID


def dev_tenant_ids(path: Path, *, samples: bool) -> list[UUID]:
    """The developer's own workspace tenant, plus the synthetic tenants when samples are on."""
    document = json.loads(path.read_text(encoding="utf-8"))
    tenants = [document["workspace"], *(document["tenants"] if samples else [])]
    return [UUID(item["id"]) for item in tenants]
