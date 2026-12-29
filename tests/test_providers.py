import pytest

from deep_research_from_scratch.errors import (
    ConfigurationError,
    ProviderError,
    RateLimitError,
)
from deep_research_from_scratch.providers.search import (
    FixtureSearch,
    TavilySearch,
    search_with_retry,
)


class Flaky:
    name, is_fixture = "flaky", False

    def __init__(self, failures, exc):
        self.failures, self.exc, self.calls = failures, exc, 0

    async def search(self, query, *, max_results, topic="general"):
        self.calls += 1
        if self.calls <= self.failures:
            raise self.exc
        return [{"url": "https://ex.org", "title": "ok"}]


async def test_retry_recovers_from_transient_errors():
    p = Flaky(2, RateLimitError("flaky"))
    assert await search_with_retry(p, "q", max_results=1, retries=2, base_delay=0)
    assert p.calls == 3


async def test_retry_gives_up_and_does_not_retry_permanent_errors():
    p = Flaky(5, ProviderError("flaky", "down", retryable=True))
    with pytest.raises(ProviderError):
        await search_with_retry(p, "q", max_results=1, retries=1, base_delay=0)
    assert p.calls == 2
    p = Flaky(5, ProviderError("flaky", "bad key"))
    with pytest.raises(ProviderError):
        await search_with_retry(p, "q", max_results=1, retries=3, base_delay=0)
    assert p.calls == 1


async def test_fixture_provider_simulates_failures_and_is_labelled():
    f = FixtureSearch()
    assert f.is_fixture
    with pytest.raises(RateLimitError):
        await f.search("rate limit test", max_results=2)
    with pytest.raises(ProviderError):
        await f.search("outage test", max_results=2)
    assert await f.search("unknown topic xyz", max_results=2) == []


def test_tavily_requires_key():
    with pytest.raises(ConfigurationError, match="TAVILY_API_KEY"):
        TavilySearch()


async def test_tavily_error_mapping(monkeypatch):
    from tavily import errors as te

    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    t = TavilySearch(timeout_s=1)

    async def raise_usage(*a, **k):
        raise te.UsageLimitExceededError("limit")

    async def raise_net(*a, **k):
        raise ConnectionError("boom")

    t._client.search = raise_usage
    with pytest.raises(RateLimitError):
        await t.search("q", max_results=1)
    t._client.search = raise_net
    with pytest.raises(ProviderError) as e:
        await t.search("q", max_results=1)
    assert e.value.retryable and "tvly-test" not in str(e.value)
