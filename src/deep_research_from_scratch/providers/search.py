"""Search provider adapters.

``SearchProvider.search`` returns raw result dicts in a common shape
(url, title, content, raw_content, score, published_date). Failures raise
``ProviderError``; adapters never return mock data on failure.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Protocol

from deep_research_from_scratch.errors import (
    ConfigurationError,
    ProviderError,
    RateLimitError,
)


class SearchProvider(Protocol):
    """Interface for search adapters."""

    name: str
    is_fixture: bool

    async def search(self, query: str, *, max_results: int, topic: str = "general") -> list[dict]:
        """Run one query and return raw results."""
        ...


class TavilySearch:
    """Tavily adapter (live web search; sends the query text to Tavily)."""

    name = "tavily"
    is_fixture = False

    def __init__(self, timeout_s: int = 30):
        """Create the async client lazily-validated from TAVILY_API_KEY."""
        from tavily import AsyncTavilyClient

        key = os.getenv("TAVILY_API_KEY")
        if not key or key.startswith("your-"):
            raise ConfigurationError("TAVILY_API_KEY is not set. Get a key at https://tavily.com and add it to .env.")
        self._client = AsyncTavilyClient(api_key=key)
        self._timeout = timeout_s

    async def search(self, query: str, *, max_results: int, topic: str = "general") -> list[dict]:
        """Search Tavily, mapping its errors to ProviderError subclasses."""
        from tavily import errors as te

        try:
            resp = await asyncio.wait_for(
                self._client.search(query, max_results=max_results, topic=topic, include_raw_content=True),
                timeout=self._timeout,
            )
        except TimeoutError as exc:
            raise ProviderError(self.name, f"timed out after {self._timeout}s", retryable=True) from exc
        except te.UsageLimitExceededError as exc:
            raise RateLimitError(self.name, "usage limit exceeded (check your Tavily plan/credits)") from exc
        except (te.InvalidAPIKeyError, te.MissingAPIKeyError, te.ForbiddenError) as exc:
            raise ProviderError(self.name, "authentication failed — check TAVILY_API_KEY") from exc
        except te.BadRequestError as exc:
            raise ProviderError(self.name, f"bad request: {exc}") from exc
        except te.TimeoutError as exc:
            raise ProviderError(self.name, "timed out", retryable=True) from exc
        except Exception as exc:  # network errors, 5xx
            raise ProviderError(self.name, f"unavailable ({type(exc).__name__})", retryable=True) from exc
        return list(resp.get("results", []))


class FixtureSearch:
    """Deterministic offline TEST provider backed by JSON fixtures.

    Results are flagged ``is_fixture`` and labelled in every report. Not research.
    A fixture entry may specify ``"error": "rate_limit" | "outage"`` to simulate failures.
    """

    name = "fixtures"
    is_fixture = True

    def __init__(self, fixtures_dir: str | None = None):
        """Load all *.json fixture files."""
        d = Path(fixtures_dir) if fixtures_dir else Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "search"
        if not d.is_dir():
            raise ConfigurationError(f"Fixture directory not found: {d}")
        self._data: dict[str, dict] = {}
        for f in sorted(d.glob("*.json")):
            for entry in json.loads(f.read_text(encoding="utf-8")):
                self._data[entry["match"].lower()] = entry

    async def search(self, query: str, *, max_results: int, topic: str = "general") -> list[dict]:
        """Return results of the first fixture whose ``match`` keyword occurs in the query."""
        q = query.lower()
        for match, entry in self._data.items():
            if match in q or match == "*":
                if entry.get("error") == "rate_limit":
                    raise RateLimitError(self.name, "simulated rate limit (fixture)")
                if entry.get("error") == "outage":
                    raise ProviderError(self.name, "simulated outage (fixture)", retryable=True)
                return [dict(r) for r in entry["results"][:max_results]]
        return []


def get_search_provider(settings) -> SearchProvider:
    """Build the configured search adapter. Never falls back silently."""
    if settings.search_provider == "fixtures":
        return FixtureSearch(settings.fixtures_dir)
    return TavilySearch(timeout_s=settings.budgets.search_timeout_s)


async def search_with_retry(provider: SearchProvider, query: str, *, max_results: int,
                            retries: int, topic: str = "general", base_delay: float = 1.0) -> list[dict]:
    """Retry retryable provider errors with exponential backoff."""
    attempt = 0
    while True:
        try:
            return await provider.search(query, max_results=max_results, topic=topic)
        except ProviderError as exc:
            if not exc.retryable or attempt >= retries:
                raise
            await asyncio.sleep(base_delay * (2 ** attempt))
            attempt += 1
