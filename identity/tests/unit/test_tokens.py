import json
import time
from pathlib import Path
from uuid import UUID

import httpx
import jsonschema
import pytest
from agentos_auth import InvalidTokenError, Principal, TokenVerifier
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agentos_identity.adapters.keys import SigningKeys, public_jwk
from agentos_identity.domain.tokens import access_claims, service_claims
from tests.conftest import CLAIMS_SCHEMA, pem

ADA = UUID("a1000000-0000-4000-8000-000000000001")
NORTHWIND = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
SESSION = UUID("5e551011-0000-4000-8000-000000000001")


def verifier(keys: SigningKeys) -> TokenVerifier:
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=keys.jwks()))
    )
    return TokenVerifier("http://identity:8000/internal/v1/jwks", http)


def test_kid_is_the_rfc8037_thumbprint() -> None:
    # RFC 8037 appendix A.1/A.3 test key and its RFC 7638 thumbprint.
    raw = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
    key = Ed25519PrivateKey.from_private_bytes(raw)
    jwk = public_jwk(key.public_key())
    assert jwk == {
        "crv": "Ed25519",
        "kty": "OKP",
        "x": "11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo",
        "kid": "kPrK_qmxVWaYVA9wwBF6Iuo3vVzz7TxHCTwXBygrS4k",
        "use": "sig",
        "alg": "EdDSA",
    }


def test_load_reads_signing_key_and_previous_key(secrets_dir: Path) -> None:
    previous = Ed25519PrivateKey.generate()
    (secrets_dir / "signing_key.previous.pem").write_text(pem(previous))
    keys = SigningKeys.load(secrets_dir)
    kids = [key["kid"] for key in keys.jwks()["keys"]]
    assert kids == [keys.kid, public_jwk(previous.public_key())["kid"]]


async def test_access_token_verifies_with_shared_verifier(secrets_dir: Path) -> None:
    keys = SigningKeys.load(secrets_dir)
    now = int(time.time())
    claims = access_claims(
        user_id=ADA,
        tenant_id=NORTHWIND,
        role="admin",
        platform_operator=False,
        session_id=SESSION,
        issued_at=now,
        ttl_seconds=900,
        token_id="6c9a8f5e-0000-4000-8000-000000000001",
    )
    jsonschema.validate(claims, json.loads(CLAIMS_SCHEMA.read_text()))
    assert claims["exp"] - claims["iat"] == 900

    principal = await verifier(keys).verify(keys.sign(claims))

    assert principal == Principal(
        subject="a1000000-0000-4000-8000-000000000001",
        kind="user",
        tenant_id=NORTHWIND,
        role="admin",
        platform_operator=False,
        session_id=SESSION,
    )


async def test_operator_token_without_tenant(secrets_dir: Path) -> None:
    keys = SigningKeys.load(secrets_dir)
    claims = access_claims(
        user_id=UUID("d4000000-0000-4000-8000-000000000001"),
        tenant_id=None,
        role=None,
        platform_operator=True,
        session_id=SESSION,
        issued_at=int(time.time()),
        ttl_seconds=900,
        token_id="6c9a8f5e-0000-4000-8000-000000000002",
    )
    assert (claims["tid"], claims["role"]) == (None, None)
    jsonschema.validate(claims, json.loads(CLAIMS_SCHEMA.read_text()))
    principal = await verifier(keys).verify(keys.sign(claims))
    assert (principal.tenant_id, principal.role, principal.platform_operator) == (None, None, True)
    assert principal.satisfies("operator") is True
    assert principal.satisfies("viewer") is False


def test_tenant_and_role_must_come_together() -> None:
    with pytest.raises(ValueError, match="tenant and role"):
        access_claims(
            user_id=ADA,
            tenant_id=NORTHWIND,
            role=None,
            platform_operator=False,
            session_id=SESSION,
            issued_at=0,
            ttl_seconds=900,
            token_id="x",
        )


async def test_service_token_claims(secrets_dir: Path) -> None:
    keys = SigningKeys.load(secrets_dir)
    claims = service_claims(
        service_id="licensing", issued_at=int(time.time()), ttl_seconds=300, token_id="t-1"
    )
    jsonschema.validate(claims, json.loads(CLAIMS_SCHEMA.read_text()))
    principal = await verifier(keys).verify(keys.sign(claims))
    assert principal == Principal(subject="service:licensing", kind="service")
    assert principal.service_id == "licensing"


async def test_expired_and_foreign_tokens_are_rejected(secrets_dir: Path) -> None:
    keys = SigningKeys.load(secrets_dir)
    expired = service_claims(
        service_id="licensing", issued_at=int(time.time()) - 3600, ttl_seconds=300, token_id="t"
    )
    with pytest.raises(InvalidTokenError):
        await verifier(keys).verify(keys.sign(expired))

    other = SigningKeys(Ed25519PrivateKey.generate())
    fresh = service_claims(
        service_id="licensing", issued_at=int(time.time()), ttl_seconds=300, token_id="t"
    )
    with pytest.raises(InvalidTokenError):
        await verifier(keys).verify(other.sign(fresh))


def test_rejects_non_ed25519_key(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ec import SECP256R1, generate_private_key

    ec = generate_private_key(SECP256R1()).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    (tmp_path / "signing_key.pem").write_bytes(ec)
    with pytest.raises(ValueError, match="Ed25519"):
        SigningKeys.load(tmp_path)
