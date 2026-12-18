import hashlib
import hmac
import json
import logging
import re
import threading
from pathlib import Path

_log = logging.getLogger("agentos.identity.service_clients")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_UNKNOWN = "0" * 64


class ServiceClientsUnavailableError(RuntimeError):
    pass


class ServiceClients:
    """Module id -> sha256 hex of its service_secret, from the provisioned service_clients.json.

    Provisioning rewrites the file when modules are added, so it is re-read whenever its
    modification time, size or inode changes.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._stamp: tuple[int, int, int] | None = None
        self._clients: dict[str, str] = {}
        self._lock = threading.Lock()

    def _current(self) -> dict[str, str]:
        try:
            stat = self._path.stat()
        except OSError as exc:
            raise ServiceClientsUnavailableError("service_clients.json is not readable") from exc
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
        with self._lock:
            if stamp != self._stamp:
                self._clients = self._parse()
                self._stamp = stamp
                _log.info("service clients loaded", extra={"fields": {"count": len(self._clients)}})
            return self._clients

    def _parse(self) -> dict[str, str]:
        try:
            document = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ServiceClientsUnavailableError("service_clients.json is invalid") from exc
        if not isinstance(document, dict):
            raise ServiceClientsUnavailableError("service_clients.json is invalid")
        return {
            str(module): str(digest).lower()
            for module, digest in document.items()
            if isinstance(digest, str) and _DIGEST.match(digest.lower())
        }

    def known(self) -> frozenset[str]:
        return frozenset(self._current())

    def verify(self, service_id: str, secret: str) -> bool:
        clients = self._current()
        presented = hashlib.sha256(secret.encode()).hexdigest()
        expected = clients.get(service_id, _UNKNOWN)
        return hmac.compare_digest(presented, expected) and service_id in clients
