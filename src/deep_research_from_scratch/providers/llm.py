"""LLM adapter: lazy, role-based model construction.

Models are created on first use (not at import), so graphs import without API
keys. Tests register overrides with ``set_model_override``.
"""

from __future__ import annotations

from typing import Any

from deep_research_from_scratch.config import get_settings

_overrides: dict[str, Any] = {}
_cache: dict[tuple[str, str, int | None], Any] = {}


def set_model_override(role: str, model: Any | None) -> None:
    """Inject a model for a role (tests / evaluation). ``None`` removes it."""
    if model is None:
        _overrides.pop(role, None)
    else:
        _overrides[role] = model


def clear_overrides() -> None:
    """Remove all injected models and cached instances."""
    _overrides.clear()
    _cache.clear()


def get_model(role: str, *, max_tokens: int | None = None) -> Any:
    """Return the chat model for a role ("scope", "research", "summarize", ...)."""
    if role in _overrides:
        return _overrides[role]
    settings = get_settings()
    spec = settings.models[role]
    key = (role, spec, max_tokens)
    if key not in _cache:
        settings.validate(roles=[role]) if settings.search_provider == "tavily" else _validate_llm_only(settings, role)
        from langchain.chat_models import init_chat_model

        provider, model = spec.split(":", 1)
        kwargs: dict[str, Any] = {"temperature": 0.0, "max_retries": settings.budgets.max_retries}
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        _cache[key] = init_chat_model(model=model, model_provider=provider, **kwargs)
    return _cache[key]


def _validate_llm_only(settings, role: str) -> None:
    missing = [k for k in settings.missing_keys([role]) if k != "TAVILY_API_KEY"]
    if missing:
        from deep_research_from_scratch.errors import ConfigurationError

        raise ConfigurationError(f"Missing {', '.join(missing)} for model role '{role}'.")


def validate_configuration() -> None:
    """Startup check: keys for every non-overridden model role and the search provider."""
    settings = get_settings()
    roles = [r for r in settings.models if r not in _overrides]
    missing = settings.missing_keys(roles)
    if not roles and settings.offline:
        missing = []
    if missing:
        settings.validate(roles)  # raises with the actionable message
