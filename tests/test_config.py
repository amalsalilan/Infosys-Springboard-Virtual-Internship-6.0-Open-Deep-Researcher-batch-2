import pytest

from deep_research_from_scratch.config import Budgets, Settings
from deep_research_from_scratch.errors import ConfigurationError


def test_missing_keys_reported_without_values(monkeypatch):
    monkeypatch.setenv("ODR_SEARCH_PROVIDER", "tavily")
    monkeypatch.setenv("GOOGLE_API_KEY", "secret-value-123")
    with pytest.raises(ConfigurationError) as e:
        Settings.from_env().validate()
    assert "TAVILY_API_KEY" in str(e.value) and "secret-value-123" not in str(e.value) and "GOOGLE_API_KEY" not in str(e.value)


def test_placeholder_key_counts_as_missing(monkeypatch):
    monkeypatch.setenv("ODR_SEARCH_PROVIDER", "tavily")
    monkeypatch.setenv("TAVILY_API_KEY", "your-tavily-api-key-here")
    assert "TAVILY_API_KEY" in Settings.from_env().missing_keys()


def test_fixture_mode_needs_no_search_key():
    s = Settings.from_env()
    assert s.offline and "TAVILY_API_KEY" not in s.missing_keys()


def test_model_override_and_invalid_values(monkeypatch):
    monkeypatch.setenv("ODR_MODEL_WRITER", "openai:gpt-4.1")
    s = Settings.from_env()
    assert s.models["writer"] == "openai:gpt-4.1" and "OPENAI_API_KEY" in s.missing_keys(["writer"])
    monkeypatch.setenv("ODR_MODEL_WRITER", "gpt-4.1")
    with pytest.raises(ConfigurationError):
        Settings.from_env()
    monkeypatch.delenv("ODR_MODEL_WRITER")
    monkeypatch.setenv("ODR_MAX_SEARCH_CALLS", "lots")
    with pytest.raises(ConfigurationError):
        Budgets.from_env()
    monkeypatch.setenv("ODR_SEARCH_PROVIDER", "mock")
    with pytest.raises(ConfigurationError):
        Settings.from_env()


def test_get_model_without_key_raises_actionable_error(monkeypatch):
    from deep_research_from_scratch.providers.llm import get_model

    with pytest.raises(ConfigurationError, match="GOOGLE_API_KEY"):
        get_model("writer")
