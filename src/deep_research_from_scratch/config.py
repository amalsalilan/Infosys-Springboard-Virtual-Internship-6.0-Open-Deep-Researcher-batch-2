"""Runtime configuration, budgets and startup validation.

All settings come from environment variables so that LangGraph dev, Docker and
tests share one source of truth. Nothing here contacts a provider; validation
only checks that the configuration is internally consistent and that required
keys are *present* (their values are never printed or logged).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from deep_research_from_scratch.errors import ConfigurationError

#: Models per role. Format: "<provider>:<model>" (init_chat_model syntax).
DEFAULT_MODELS = {
    "scope": "google_genai:gemini-2.5-flash-lite",
    "research": "google_genai:gemini-2.5-pro",
    "summarize": "google_genai:gemini-2.5-flash",
    "compress": "google_genai:gemini-2.5-pro",
    "supervisor": "google_genai:gemini-2.5-pro",
    "writer": "google_genai:gemini-2.5-pro",
}

#: Which env var holds the key for each provider prefix.
PROVIDER_KEYS = {
    "google_genai": "GOOGLE_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "tavily": "TAVILY_API_KEY",
}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer, got {raw!r}.") from exc
    if value < 0:
        raise ConfigurationError(f"{name} must be >= 0, got {value}.")
    return value


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Budgets:
    """Hard limits that bound a single research run."""

    max_search_calls: int = 12          # total search tool calls per run
    max_searches_per_researcher: int = 4
    max_researcher_loops: int = 6       # LLM↔tool rounds per researcher
    max_supervisor_iterations: int = 4
    max_concurrent_researchers: int = 3
    max_results_per_search: int = 4
    max_sources: int = 30               # sources kept in the registry
    max_sources_per_domain: int = 3     # diversity control
    max_followup_queries: int = 3       # gap-driven follow-up searches
    max_model_calls: int = 60
    max_retries: int = 2
    search_timeout_s: int = 30
    max_run_seconds: int = 900
    max_source_chars: int = 20_000      # untrusted text kept per source
    max_report_words: int = 2_500

    @classmethod
    def from_env(cls) -> Budgets:
        """Build budgets from ``ODR_*`` environment variables."""
        kwargs = {}
        for f in cls.__dataclass_fields__.values():
            kwargs[f.name] = _int(f"ODR_{f.name.upper()}", f.default)  # type: ignore[arg-type]
        b = cls(**kwargs)
        if b.max_concurrent_researchers < 1:
            raise ConfigurationError("ODR_MAX_CONCURRENT_RESEARCHERS must be >= 1.")
        return b


@dataclass(frozen=True)
class Settings:
    """Resolved runtime settings."""

    search_provider: str = "tavily"     # "tavily" | "fixtures"
    models: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MODELS))
    budgets: Budgets = field(default_factory=Budgets)
    review_brief: bool = False          # pause for human review of the brief
    max_source_age_days: int = 0        # 0 = no recency filter
    fixtures_dir: str | None = None

    @property
    def offline(self) -> bool:
        """Return True when running on deterministic test fixtures."""
        return self.search_provider == "fixtures"

    @classmethod
    def from_env(cls) -> Settings:
        """Read settings from the environment (no validation of keys)."""
        provider = os.getenv("ODR_SEARCH_PROVIDER", "tavily").strip().lower()
        if provider not in {"tavily", "fixtures"}:
            raise ConfigurationError(
                f"ODR_SEARCH_PROVIDER must be 'tavily' or 'fixtures', got {provider!r}."
            )
        models = dict(DEFAULT_MODELS)
        for role in DEFAULT_MODELS:
            override = os.getenv(f"ODR_MODEL_{role.upper()}")
            if override:
                if ":" not in override:
                    raise ConfigurationError(
                        f"ODR_MODEL_{role.upper()} must look like 'provider:model', got {override!r}."
                    )
                models[role] = override
        return cls(
            search_provider=provider,
            models=models,
            budgets=Budgets.from_env(),
            review_brief=_bool("ODR_REVIEW_BRIEF", False),
            max_source_age_days=_int("ODR_MAX_SOURCE_AGE_DAYS", 0),
            fixtures_dir=os.getenv("ODR_FIXTURES_DIR"),
        )

    def missing_keys(self, roles: list[str] | None = None) -> list[str]:
        """Return env var names that are required but unset."""
        needed: set[str] = set()
        for role in roles or list(self.models):
            prefix = self.models[role].split(":", 1)[0]
            if prefix in PROVIDER_KEYS:
                needed.add(PROVIDER_KEYS[prefix])
        if self.search_provider == "tavily":
            needed.add("TAVILY_API_KEY")
        return sorted(k for k in needed if not os.getenv(k) or os.getenv(k, "").startswith("your-"))

    def validate(self, roles: list[str] | None = None) -> None:
        """Raise ConfigurationError with an actionable message if keys are missing."""
        missing = self.missing_keys(roles)
        if missing:
            raise ConfigurationError(
                "Missing required environment variables: "
                + ", ".join(missing)
                + ". Copy .env.example to .env and set them, or set "
                "ODR_SEARCH_PROVIDER=fixtures for the offline TEST mode (fixtures, not live research)."
            )


def get_settings() -> Settings:
    """Return settings for the current process (re-read each call; cheap)."""
    return Settings.from_env()


def tracing_enabled() -> bool:
    """Return True when LangSmith tracing would upload run data."""
    return _bool("LANGSMITH_TRACING", False) or _bool("LANGCHAIN_TRACING_V2", False)
