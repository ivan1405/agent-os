import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "alembic.ini"


def upgrade(url: URL | str, revision: str = "head") -> None:
    config = Config(os.environ.get("AGENTOS_ALEMBIC_CONFIG", str(DEFAULT_CONFIG)))
    config.attributes["url"] = url
    command.upgrade(config, revision)
