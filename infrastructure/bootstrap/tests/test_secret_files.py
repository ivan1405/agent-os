import hashlib
import json
from pathlib import Path

from conftest import MODULES

from agentos_bootstrap.catalog import Module, parse_catalog
from agentos_bootstrap.secret_files import generate_secrets


def _read(root: Path, name: str) -> str:
    return (root / name).read_text()


def test_creates_per_module_secrets_and_derived_files(tmp_path: Path) -> None:
    handled = generate_secrets(tmp_path, MODULES, chown=False)

    assert handled == ["api-gateway", "identity", "registry"]
    assert sorted(p.name for p in (tmp_path / "registry").iterdir()) == [
        "broker_password",
        "db_password",
        "service_secret",
    ]
    assert sorted(p.name for p in (tmp_path / "api-gateway").iterdir()) == [
        "broker_password",
        "service_secret",
    ]
    assert _read(tmp_path, "identity/signing_key.pem").startswith("-----BEGIN PRIVATE KEY-----")
    clients = json.loads(_read(tmp_path, "identity/service_clients.json"))
    registry_secret = _read(tmp_path, "registry/service_secret")
    assert clients["registry"] == hashlib.sha256(registry_secret.encode()).hexdigest()
    assert sorted(clients) == ["api-gateway", "identity", "registry"]
    assert (tmp_path / "registry/db_password").stat().st_mode & 0o777 == 0o400


def test_nats_config_grants_each_module_only_its_own_subjects(tmp_path: Path) -> None:
    generate_secrets(tmp_path, MODULES, chown=False)
    config = json.loads(_read(tmp_path, "nats/nats.json"))
    users = {user["user"]: user for user in config["accounts"]["AGENTOS"]["users"]}

    assert sorted(users) == ["admin", "api-gateway", "identity", "registry"]
    assert users["registry"]["password"] == _read(tmp_path, "registry/broker_password")
    assert "events.agent.registered.v1" in users["registry"]["permissions"]["publish"]["allow"]
    assert "events.agent.registered.v1" not in users["identity"]["permissions"]["publish"]["allow"]
    assert users["admin"]["password"] == _read(tmp_path, "nats/admin_password")


def test_rerun_keeps_existing_secrets_and_adds_new_modules(tmp_path: Path) -> None:
    generate_secrets(tmp_path, MODULES, chown=False)
    before = {
        name: _read(tmp_path, name)
        for name in (
            "registry/db_password",
            "identity/signing_key.pem",
            "postgres/password",
            "nats/admin_password",
        )
    }
    finops = Module("finops", database=True, publishes=(), consumes=("usage.recorded.v1",))

    generate_secrets(tmp_path, [*MODULES, finops], chown=False)

    assert {name: _read(tmp_path, name) for name in before} == before
    clients = json.loads(_read(tmp_path, "identity/service_clients.json"))
    assert sorted(clients) == ["api-gateway", "finops", "identity", "registry"]
    assert (tmp_path / "finops/db_password").exists()


def test_parses_catalog_documents() -> None:
    document = {
        "schema_version": 1,
        "modules": [
            {
                "id": "model-gateway",
                "service": {"database": False},
                "events": {"publishes": [], "consumes": ["run.completed.v1"]},
            }
        ],
    }
    [module] = parse_catalog(document)
    assert module == Module("model-gateway", False, (), ("run.completed.v1",))
    assert module.database_name == "model_gateway"
