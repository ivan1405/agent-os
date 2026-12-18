import logging
import re
import time
from collections.abc import Callable
from uuid import uuid4

from agentos_service_kit import ApiError

from agentos_identity.adapters.service_clients import (
    ServiceClients,
    ServiceClientsUnavailableError,
)
from agentos_identity.application.auth import TokenSigner
from agentos_identity.domain.tokens import service_claims

_log = logging.getLogger("agentos.identity.service_tokens")
_MODULE_ID = re.compile(r"^[a-z][a-z0-9-]{1,39}$")


class ServiceTokenService:
    def __init__(
        self,
        clients: ServiceClients,
        signer: TokenSigner,
        *,
        ttl_seconds: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._clients = clients
        self._signer = signer
        self._ttl = ttl_seconds
        self._clock = clock

    def issue(self, service_id: str, secret: str) -> tuple[str, int]:
        try:
            valid = bool(_MODULE_ID.match(service_id)) and self._clients.verify(service_id, secret)
        except ServiceClientsUnavailableError:
            _log.error("service clients unavailable")
            raise ApiError(
                503, "dependency_unavailable", "Service credentials are unavailable."
            ) from None
        if not valid:
            _log.warning("service token rejected")
            raise ApiError(401, "unauthenticated", "Unknown service or wrong secret.")
        claims = service_claims(
            service_id=service_id,
            issued_at=int(self._clock()),
            ttl_seconds=self._ttl,
            token_id=str(uuid4()),
        )
        return self._signer.sign(claims), self._ttl
