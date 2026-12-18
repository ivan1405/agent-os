from alembic import command
from alembic.config import Config

from agentos_distribution.settings import Settings


def upgrade(settings: Settings, revision: str = "head") -> None:
    config = Config()
    config.set_main_option("script_location", str(settings.migrations_path))
    config.attributes["database_url"] = settings.resolved_database_url()
    command.upgrade(config, revision)
