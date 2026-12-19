import pytest

from agentos_licensing.config import Settings

ENV = {"AGENTOS_DATABASE_URL": "postgresql+psycopg://licensing:secret@postgres/licensing"}


def test_development_licences_default_to_none_and_accept_only_all_or_none() -> None:
    assert Settings.from_env(ENV).dev_licenses == "none"
    assert Settings.from_env({**ENV, "AGENTOS_DEV_LICENSES": "all"}).dev_licenses == "all"
    with pytest.raises(ValueError, match="AGENTOS_DEV_LICENSES"):
        Settings.from_env({**ENV, "AGENTOS_DEV_LICENSES": "yes"})
