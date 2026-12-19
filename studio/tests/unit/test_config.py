import pytest

from agentos_studio.config import Settings


def test_drafts_are_offered_live_providers_and_no_tools_by_default() -> None:
    settings = Settings.from_env({})
    assert (settings.providers, settings.tools) == (("openai", "anthropic"), ())


def test_sample_data_adds_the_simulated_provider_and_the_synthetic_tool() -> None:
    settings = Settings.from_env({"AGENTOS_SAMPLE_DATA": "on"})
    assert (settings.providers, settings.tools) == (
        ("local", "openai", "anthropic"),
        ("catalog.search",),
    )


def test_explicit_lists_win_over_the_sample_switch() -> None:
    settings = Settings.from_env(
        {"AGENTOS_SAMPLE_DATA": "on", "AGENTOS_STUDIO_PROVIDERS": "anthropic"}
    )
    assert settings.providers == ("anthropic",)


def test_an_unknown_sample_switch_value_is_refused() -> None:
    with pytest.raises(ValueError, match="AGENTOS_SAMPLE_DATA"):
        Settings.from_env({"AGENTOS_SAMPLE_DATA": "yes"})
