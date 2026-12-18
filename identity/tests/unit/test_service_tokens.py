import hashlib
import json
import os
from pathlib import Path

import pytest
from agentos_service_kit import ApiError

from agentos_identity.adapters.keys import SigningKeys
from agentos_identity.adapters.service_clients import (
    ServiceClients,
    ServiceClientsUnavailableError,
)
from agentos_identity.application.service_tokens import ServiceTokenService
from tests.conftest import write_service_clients


def test_verify_against_sha256_digests(secrets_dir: Path) -> None:
    clients = ServiceClients(secrets_dir / "service_clients.json")
    assert clients.known() == frozenset({"licensing", "api-gateway", "governance"})
    assert clients.verify("licensing", "licensing-test-secret") is True
    assert clients.verify("licensing", "gateway-test-secret") is False
    assert clients.verify("registry", "licensing-test-secret") is False


def test_rereads_file_when_provisioning_rewrites_it(secrets_dir: Path) -> None:
    path = secrets_dir / "service_clients.json"
    clients = ServiceClients(path)
    assert clients.verify("registry", "registry-secret") is False

    replacement = secrets_dir / ".service_clients.json.tmp"
    write_service_clients(
        replacement, {"licensing": "licensing-test-secret", "registry": "registry-secret"}
    )
    os.replace(replacement, path)

    assert clients.verify("registry", "registry-secret") is True
    assert clients.known() == frozenset({"licensing", "registry"})


def test_ignores_malformed_digests(tmp_path: Path) -> None:
    path = tmp_path / "service_clients.json"
    good = hashlib.sha256(b"s").hexdigest()
    path.write_text(json.dumps({"licensing": good, "finops": "not-a-digest", "audit": 7}))
    assert ServiceClients(path).known() == frozenset({"licensing"})


def test_missing_file_is_unavailable(tmp_path: Path) -> None:
    with pytest.raises(ServiceClientsUnavailableError):
        ServiceClients(tmp_path / "service_clients.json").verify("licensing", "x")


def test_issue_and_reject(secrets_dir: Path) -> None:
    service = ServiceTokenService(
        ServiceClients(secrets_dir / "service_clients.json"),
        SigningKeys.load(secrets_dir),
        ttl_seconds=300,
        clock=lambda: 1_800_000_000,
    )
    token, expires_in = service.issue("licensing", "licensing-test-secret")
    assert expires_in == 300
    assert token.count(".") == 2

    with pytest.raises(ApiError) as wrong:
        service.issue("licensing", "wrong")
    assert (wrong.value.status, wrong.value.code) == (401, "unauthenticated")

    with pytest.raises(ApiError) as invalid_id:
        service.issue("Licensing!", "licensing-test-secret")
    assert invalid_id.value.status == 401


def test_issue_fails_closed_without_client_file(secrets_dir: Path) -> None:
    service = ServiceTokenService(
        ServiceClients(secrets_dir / "missing.json"), SigningKeys.load(secrets_dir), ttl_seconds=300
    )
    with pytest.raises(ApiError) as unavailable:
        service.issue("licensing", "licensing-test-secret")
    assert (unavailable.value.status, unavailable.value.code) == (503, "dependency_unavailable")
