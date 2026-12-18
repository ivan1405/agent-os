"""Generate per-module secret files once and keep them stable across runs.

Layout of the shared `secrets` volume (each service mounts only its own directory):

    <module>/service_secret, broker_password, db_password (stateful modules)
    identity/signing_key.pem, identity/service_clients.json
    postgres/password
    nats/admin_password, nats/system_password, nats/nats.json
"""

import hashlib
import json
import os
import secrets
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from agentos_messaging import BrokerUser, nats_config
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agentos_bootstrap.catalog import Module

SERVICE_UID = 10001
POSTGRES_UID = 70


@dataclass(frozen=True)
class Owner:
    uid: int
    gid: int
    mode: int


SERVICE_DIR = Owner(SERVICE_UID, SERVICE_UID, 0o500)
SERVICE_FILE = Owner(SERVICE_UID, SERVICE_UID, 0o400)


def _token() -> str:
    return secrets.token_urlsafe(32)


def _signing_key() -> str:
    return (
        Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )


class SecretStore:
    def __init__(self, root: Path, *, chown: bool) -> None:
        self._root = root
        self._chown = chown

    def _apply(self, path: Path, owner: Owner) -> None:
        if self._chown:
            os.chown(path, owner.uid, owner.gid)
        path.chmod(owner.mode)

    def directory(self, name: str, owner: Owner) -> None:
        path = self._root / name
        path.mkdir(parents=True, exist_ok=True)
        if not self._chown:
            owner = Owner(owner.uid, owner.gid, owner.mode | 0o700)
        self._apply(path, owner)

    def write(self, name: str, content: str, owner: Owner) -> None:
        path = self._root / name
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text(content)
        self._apply(temporary, owner)
        os.replace(temporary, path)

    def ensure(self, name: str, generate: Callable[[], str], owner: Owner) -> str:
        path = self._root / name
        if not path.exists():
            self.write(name, generate(), owner)
        else:
            self._apply(path, owner)
        return path.read_text()


def generate_secrets(root: Path, modules: Iterable[Module], *, chown: bool) -> list[str]:
    """Create missing secrets and rewrite derived files. Returns the module ids handled."""
    store = SecretStore(root, chown=chown)
    service_secrets: dict[str, str] = {}
    broker_users: list[BrokerUser] = []
    handled: list[str] = []
    for module in sorted(modules, key=lambda item: item.id):
        store.directory(module.id, SERVICE_DIR)
        service_secrets[module.id] = store.ensure(
            f"{module.id}/service_secret", _token, SERVICE_FILE
        )
        broker_password = store.ensure(f"{module.id}/broker_password", _token, SERVICE_FILE)
        if module.database:
            store.ensure(f"{module.id}/db_password", _token, SERVICE_FILE)
        broker_users.append(
            BrokerUser(module.id, broker_password, module.publishes, module.consumes)
        )
        handled.append(module.id)

    if "identity" in service_secrets:
        store.ensure("identity/signing_key.pem", _signing_key, SERVICE_FILE)
        clients = {
            module_id: hashlib.sha256(secret.encode()).hexdigest()
            for module_id, secret in service_secrets.items()
        }
        store.write("identity/service_clients.json", json.dumps(clients, indent=2), SERVICE_FILE)

    store.directory("postgres", Owner(POSTGRES_UID, SERVICE_UID, 0o550))
    store.ensure("postgres/password", _token, Owner(POSTGRES_UID, SERVICE_UID, 0o440))
    store.directory("nats", Owner(0, SERVICE_UID, 0o550))
    admin_password = store.ensure("nats/admin_password", _token, Owner(0, SERVICE_UID, 0o440))
    system_password = store.ensure("nats/system_password", _token, Owner(0, SERVICE_UID, 0o440))
    config = nats_config(broker_users, admin_password, system_password=system_password)
    store.write("nats/nats.json", config, Owner(0, 0, 0o400))
    return handled
