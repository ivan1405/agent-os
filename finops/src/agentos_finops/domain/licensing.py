"""How FinOps treats tenants without an active grant."""

from typing import Literal

SkipReason = Literal["none", "expired", "suspended", "revoked", "licensing_unavailable"]
SKIP_REASONS: frozenset[str] = frozenset(
    {"none", "expired", "suspended", "revoked", "licensing_unavailable"}
)
