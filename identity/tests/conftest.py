import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

MODULE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = MODULE_ROOT.parent
MANIFEST = MODULE_ROOT / "module.yaml"
DEV_ACCOUNTS = REPO_ROOT / "contracts/auth/dev-accounts.json"
CLAIMS_SCHEMA = REPO_ROOT / "contracts/auth/claims.schema.json"

SERVICE_SECRETS = {
    "licensing": "licensing-test-secret",
    "api-gateway": "gateway-test-secret",
    "governance": "governance-test-secret",
}


def pem(key: Ed25519PrivateKey) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


def write_service_clients(path: Path, secrets: dict[str, str]) -> None:
    clients = {
        module: hashlib.sha256(secret.encode()).hexdigest() for module, secret in secrets.items()
    }
    path.write_text(json.dumps(clients))


@pytest.fixture
def secrets_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "secrets"
    directory.mkdir()
    (directory / "signing_key.pem").write_text(pem(Ed25519PrivateKey.generate()))
    write_service_clients(directory / "service_clients.json", SERVICE_SECRETS)
    return directory
