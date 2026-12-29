import pytest

from deep_research_from_scratch.providers import llm
from deep_research_from_scratch.providers import search as search_mod

KEY_VARS = ["TAVILY_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"]


@pytest.fixture(autouse=True)
def offline_env(monkeypatch):
    """Every test runs offline on fixtures with no API keys present."""
    for k in KEY_VARS:
        monkeypatch.delenv(k, raising=False)
    for k in list(__import__("os").environ):
        if k.startswith("ODR_"):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ODR_SEARCH_PROVIDER", "fixtures")
    orig = search_mod.search_with_retry

    async def fast_retry(*a, **k):
        k["base_delay"] = 0
        return await orig(*a, **k)

    monkeypatch.setattr("deep_research_from_scratch.research_core.search_with_retry", fast_retry)
    llm.clear_overrides()
    yield
    llm.clear_overrides()


@pytest.fixture
def fakes():
    from deep_research_from_scratch.testing import install_fixture_models

    return install_fixture_models()
