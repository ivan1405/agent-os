import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agentos_model_gateway.adapters.anthropic import ANTHROPIC_BASE_URL
from agentos_model_gateway.adapters.openai import OPENAI_BASE_URL

MODULE_ID = "model-gateway"
ENTITLEMENT = "model-gateway"
LIVE_PROVIDERS = ("openai", "anthropic")


def _models(value: str | None) -> frozenset[str] | None:
    names = frozenset(item.strip() for item in (value or "").split(",") if item.strip())
    return names or None


@dataclass(frozen=True, slots=True)
class Settings:
    env: str
    secrets_dir: Path
    identity_url: str
    licensing_url: str
    log_level: str
    manifest_path: Path
    live_providers: tuple[str, ...]
    provider_keys_dir: Path
    openai_base_url: str
    anthropic_base_url: str
    openai_models: frozenset[str] | None
    anthropic_models: frozenset[str] | None

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "Settings":
        env = os.environ if environ is None else environ
        secrets_dir = Path(env.get("AGENTOS_SECRETS_DIR", "/run/agentos"))
        live = tuple(
            name.strip()
            for name in env.get("AGENTOS_MODEL_GATEWAY_LIVE_PROVIDERS", "").split(",")
            if name.strip()
        )
        unknown = sorted(set(live) - set(LIVE_PROVIDERS))
        if unknown:
            raise ValueError(f"unknown live providers: {', '.join(unknown)}")
        return cls(
            env=env.get("AGENTOS_ENV", "development"),
            secrets_dir=secrets_dir,
            identity_url=env.get("AGENTOS_IDENTITY_URL", "http://identity:8000"),
            licensing_url=env.get("AGENTOS_LICENSING_URL", "http://licensing:8000"),
            log_level=env.get("AGENTOS_LOG_LEVEL", "INFO"),
            manifest_path=Path(
                env.get(
                    "AGENTOS_MANIFEST", str(Path(__file__).resolve().parents[2] / "module.yaml")
                )
            ),
            live_providers=live,
            provider_keys_dir=Path(env.get("AGENTOS_PROVIDER_KEYS_DIR", str(secrets_dir))),
            openai_base_url=env.get("AGENTOS_OPENAI_BASE_URL", OPENAI_BASE_URL),
            anthropic_base_url=env.get("AGENTOS_ANTHROPIC_BASE_URL", ANTHROPIC_BASE_URL),
            openai_models=_models(env.get("AGENTOS_OPENAI_MODELS")),
            anthropic_models=_models(env.get("AGENTOS_ANTHROPIC_MODELS")),
        )
