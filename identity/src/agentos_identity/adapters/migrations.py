from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import URL


def alembic_config(url: URL, ini: Path) -> Config:
    config = Config(str(ini))
    config.attributes["url"] = url
    return config


def upgrade(url: URL, ini: Path, revision: str = "head") -> None:
    command.upgrade(alembic_config(url, ini), revision)


def downgrade(url: URL, ini: Path, revision: str = "base") -> None:
    command.downgrade(alembic_config(url, ini), revision)
