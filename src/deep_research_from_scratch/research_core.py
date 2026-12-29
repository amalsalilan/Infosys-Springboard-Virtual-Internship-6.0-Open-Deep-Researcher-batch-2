"""Shared research execution: bounded search, normalisation, evidence extraction.

Every graph that searches goes through ``execute_searches`` so budgets,
deduplication, untrusted-content handling and error recording are identical.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from langchain_core.messages import HumanMessage, SystemMessage

from deep_research_from_scratch.budget import Usage, remaining_searches
from deep_research_from_scratch.config import Settings
from deep_research_from_scratch.errors import ConfigurationError, ProviderError
from deep_research_from_scratch.models import EvidenceItem, RunError, Source
from deep_research_from_scratch.prompts import summarize_webpage_prompt
from deep_research_from_scratch.providers.llm import get_model
from deep_research_from_scratch.providers.search import (
    get_search_provider,
    search_with_retry,
)
from deep_research_from_scratch.safety import UNTRUSTED_POLICY, wrap_untrusted
from deep_research_from_scratch.sources import deduplicate, normalize_result
from deep_research_from_scratch.state_research import Summary
from deep_research_from_scratch.utils import get_today_str

log = logging.getLogger(__name__)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def verify_excerpts(excerpts: list[str], source: Source) -> list[str]:
    """Keep only excerpts that occur verbatim (whitespace/case-insensitive) in the source."""
    haystack = _norm(source.content or source.snippet)
    return [e.strip() for e in excerpts if len(e.strip()) >= 20 and _norm(e) in haystack]


async def extract_evidence(source: Source, query: str) -> tuple[str, list[EvidenceItem], RunError | None]:
    """Summarise one source and keep verified excerpts. Falls back to the snippet on failure."""
    if not source.content.strip():
        return source.snippet, [], None
    try:
        model = get_model("summarize").with_structured_output(Summary)
        result: Summary = await model.ainvoke([
            SystemMessage(content=UNTRUSTED_POLICY),
            HumanMessage(content=summarize_webpage_prompt.format(
                webpage_content=wrap_untrusted(source.content, source_id=source.id), date=get_today_str())),
        ])
        excerpts = verify_excerpts(result.key_excerpts, source)
        items = [EvidenceItem(source_id=source.id, excerpt=e, subquestion=query) for e in excerpts[:5]]
        return result.summary, items, None
    except ConfigurationError:
        raise
    except Exception as exc:  # model failure: keep the provider snippet, record the error
        err = RunError(stage="extract_evidence", provider="llm", message=f"summary failed for {source.id}: {type(exc).__name__}")
        return source.snippet, [], err


async def execute_searches(queries: list[str], *, settings: Settings, usage: Usage | None,
                           allowance: int | None = None, known_ids: set[str] | None = None) -> dict:
    """Run up to the remaining budget of queries and return a state update.

    Returns keys: sources, evidence, errors, usage, raw_result_urls, tool_texts
    (one untrusted-wrapped text block per query, in order).
    """
    b = settings.budgets
    left = remaining_searches(usage, b.max_search_calls)
    if allowance is not None:
        left = min(left, allowance)
    runnable, skipped = queries[:left], queries[left:]
    provider = get_search_provider(settings)
    texts: list[str] = []
    errors: list[dict] = []
    sources: dict[str, dict] = {}
    evidence: list[dict] = []
    raw_urls: list[str] = []
    model_calls = 0
    failed = 0
    sem = asyncio.Semaphore(b.max_concurrent_researchers)

    async def one(query: str) -> str:
        nonlocal model_calls, failed
        async with sem:
            try:
                raw = await search_with_retry(provider, query, max_results=b.max_results_per_search, retries=b.max_retries)
            except ProviderError as exc:
                failed += 1
                errors.append(RunError(stage="search", provider=exc.provider, message=str(exc), retryable=exc.retryable).model_dump())
                return (f"SEARCH FAILED for query {query!r}: {exc}. No results were retrieved; "
                        "do not report findings for this query.")
            raw_urls.extend(r.get("url", "") for r in raw)
            normed = [s for s in (normalize_result(r, query=query, provider=provider.name, max_chars=b.max_source_chars,
                                                   is_fixture=provider.is_fixture, max_age_days=settings.max_source_age_days)
                                  for r in raw) if s]
            normed = deduplicate(normed)
            if not normed:
                return f"No results for query {query!r}."
            extracted = await asyncio.gather(*(extract_evidence(s, query) for s in normed))
            blocks = []
            for s, (summary, items, err) in zip(normed, extracted):
                if s.content.strip():
                    model_calls += 1
                if err:
                    errors.append(err.model_dump())
                    s.flags.append("unsummarized")
                sources[s.id] = s.model_dump()
                evidence.extend(i.model_dump() for i in items)
                meta = f"[{s.id}] {s.title} — {s.publisher}" + (f" (published {s.published_at})" if s.published_at else "")
                if s.flags:
                    meta += f" flags={','.join(s.flags)}"
                quoted = "\n".join(f'- "{i.excerpt}"' for i in items)
                blocks.append(f"{meta}\nURL: {s.url}\n" + wrap_untrusted(
                    f"SUMMARY: {summary}\nVERIFIED EXCERPTS:\n{quoted or '- (none verified)'}", source_id=s.id))
            return f"Results for {query!r} (cite as [source id]):\n\n" + "\n\n".join(blocks)

    texts = list(await asyncio.gather(*(one(q) for q in runnable)))
    for q in skipped:
        errors.append(RunError(stage="search", message=f"search budget exhausted; skipped query {q!r}").model_dump())
        texts.append(f"SEARCH NOT RUN for {q!r}: run search budget exhausted. Finish with the evidence you have.")
    return {
        "sources": sources,
        "evidence": evidence,
        "errors": errors,
        "raw_result_urls": raw_urls,
        "usage": {"search_calls": len(runnable), "model_calls": model_calls, "failed_calls": failed},
        "tool_texts": texts,
    }


def start_usage() -> Usage:
    """Return the initial usage record for a run."""
    return {"started_at": time.time(), "reset": True}
