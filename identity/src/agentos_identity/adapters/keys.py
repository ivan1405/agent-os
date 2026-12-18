import base64
import hashlib
import json
from pathlib import Path
from typing import Any

import jwt
from agentos_service_kit import read_secret
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

SIGNING_KEY_FILE = "signing_key.pem"
PREVIOUS_KEY_FILE = "signing_key.previous.pem"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def public_jwk(public_key: Ed25519PublicKey) -> dict[str, str]:
    raw = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    jwk = {"crv": "Ed25519", "kty": "OKP", "x": _b64url(raw)}
    thumbprint = hashlib.sha256(json.dumps(jwk, separators=(",", ":")).encode()).digest()
    return {**jwk, "kid": _b64url(thumbprint), "use": "sig", "alg": "EdDSA"}


def _private_key(pem: str) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("signing key must be an Ed25519 private key")
    return key


def _public_key(pem: str) -> Ed25519PublicKey:
    if "PRIVATE KEY" in pem:
        return _private_key(pem).public_key()
    key = serialization.load_pem_public_key(pem.encode())
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("previous signing key must be Ed25519")
    return key


class SigningKeys:
    """The current Ed25519 signing key plus optional previous public keys kept for rotation.

    The key id is the RFC 7638 thumbprint, so it is stable for a given key file.
    """

    def __init__(
        self, current: Ed25519PrivateKey, previous: list[Ed25519PublicKey] | None = None
    ) -> None:
        self._current = current
        self._jwks = [public_jwk(current.public_key())]
        self._jwks += [public_jwk(key) for key in previous or []]
        self.kid = self._jwks[0]["kid"]

    @classmethod
    def load(cls, secrets_dir: Path) -> "SigningKeys":
        current = _private_key(read_secret(secrets_dir / SIGNING_KEY_FILE))
        previous_path = secrets_dir / PREVIOUS_KEY_FILE
        previous = [_public_key(read_secret(previous_path))] if previous_path.exists() else []
        return cls(current, previous)

    def jwks(self) -> dict[str, Any]:
        return {"keys": [dict(key) for key in self._jwks]}

    def sign(self, claims: dict[str, Any]) -> str:
        return jwt.encode(
            claims, self._current, algorithm="EdDSA", headers={"kid": self.kid, "typ": "JWT"}
        )

    def derive(self, purpose: str) -> bytes:
        """A stable secret for `purpose` (for example cursor signing), derived from the key."""
        raw = self._current.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
        return hashlib.sha256(b"agentos-identity:" + purpose.encode() + b":" + raw).digest()
