from pathlib import Path

from agentos_distribution.settings import Settings


def test_external_calls_are_off_and_local_credentials_on_by_default() -> None:
    settings = Settings.from_env({})
    assert (settings.external_calls, settings.local_credentials, settings.events_enabled) == (
        False,
        True,
        True,
    )
    assert settings.public_mcp_url == "http://localhost:8080/mcp/v1"


def test_production_disables_local_test_credentials() -> None:
    assert Settings.from_env({"AGENTOS_ENV": "production"}).local_credentials is False


def test_explicit_flags_and_hosts() -> None:
    settings = Settings.from_env(
        {
            "AGENTOS_DISTRIBUTION_EXTERNAL_CALLS": "true",
            "AGENTOS_DISTRIBUTION_LOCAL_CREDENTIALS": "0",
            "AGENTOS_DISTRIBUTION_ALLOWED_HOSTS": "gateway:*, distribution ,",
        }
    )
    assert (settings.external_calls, settings.local_credentials) == (True, False)
    assert settings.allowed_hosts == ("gateway:*", "distribution")


def test_database_url_reads_the_provisioned_password(tmp_path: Path) -> None:
    (tmp_path / "db_password").write_text("p@ss/word\n")
    settings = Settings.from_env({"AGENTOS_SECRETS_DIR": str(tmp_path)})
    assert settings.resolved_database_url() == (
        "postgresql+psycopg://distribution:p%40ss%2Fword@postgres:5432/distribution"
    )


def test_explicit_database_url_wins(tmp_path: Path) -> None:
    settings = Settings.from_env(
        {"AGENTOS_SECRETS_DIR": str(tmp_path), "AGENTOS_DATABASE_URL": "postgresql+psycopg://x"}
    )
    assert settings.resolved_database_url() == "postgresql+psycopg://x"


def test_empty_overrides_from_compose_keep_the_defaults() -> None:
    settings = Settings.from_env(
        {"AGENTOS_DISTRIBUTION_ALLOWED_HOSTS": "", "AGENTOS_DISTRIBUTION_LOCAL_CREDENTIALS": ""}
    )
    assert settings.local_credentials is True
    assert settings.allowed_hosts == (
        "127.0.0.1:*",
        "localhost:*",
        "[::1]:*",
        "distribution:*",
        "api-gateway:*",
    )
