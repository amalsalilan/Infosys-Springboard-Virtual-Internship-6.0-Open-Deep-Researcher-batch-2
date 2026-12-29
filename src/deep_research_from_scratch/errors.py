"""Typed errors shared across graphs and providers."""

from __future__ import annotations


class ResearchError(Exception):
    """Base class for recoverable research errors."""


class ConfigurationError(ResearchError):
    """Configuration is missing or invalid (raised before any provider call)."""


class ProviderError(ResearchError):
    """A provider call failed. ``retryable`` marks transient failures."""

    def __init__(self, provider: str, message: str, *, retryable: bool = False):
        """Store provider name and retryability."""
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.retryable = retryable


class RateLimitError(ProviderError):
    """Provider rate limit (HTTP 429 or equivalent)."""

    def __init__(self, provider: str, message: str = "rate limited"):
        """Rate limits are retryable."""
        super().__init__(provider, message, retryable=True)


class BudgetExceeded(ResearchError):
    """A run budget (calls, sources, time) was exhausted."""


class UnsafeURLError(ResearchError):
    """A URL failed validation (scheme, host, private network)."""
