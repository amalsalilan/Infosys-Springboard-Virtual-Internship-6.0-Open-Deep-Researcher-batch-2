"""Final report generation and citation validation (shared by graphs)."""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage

from deep_research_from_scratch.citations import (
    render_bibliography,
    render_validation_section,
    validate_and_render,
)
from deep_research_from_scratch.config import get_settings
from deep_research_from_scratch.models import FinalReport, Source
from deep_research_from_scratch.prompts import final_report_prompt
from deep_research_from_scratch.providers.llm import get_model
from deep_research_from_scratch.safety import UNTRUSTED_POLICY
from deep_research_from_scratch.utils import get_today_str

FIXTURE_BANNER = ("> **Note: TEST FIXTURE OUTPUT.** This report was generated from offline test fixtures "
                  "(ODR_SEARCH_PROVIDER=fixtures). It is not live research and its sources are not real findings.")


def source_catalog(registry: dict[str, Source]) -> str:
    """One line per available source for the writer."""
    lines = []
    for s in registry.values():
        date = s.published_at or "date not provided"
        flags = f" flags={','.join(s.flags)}" if s.flags else ""
        lines.append(f"[{s.id}] {s.title} — {s.publisher} ({date}){flags}")
    return "\n".join(lines)


def collect_warnings(registry: dict[str, Source], errors: list[dict]) -> list[str]:
    """Warnings derived from state, shown in every report."""
    w = []
    failed = [e for e in errors if e.get("stage") == "search" and "budget" not in e.get("message", "")]
    skipped = [e for e in errors if "budget exhausted" in e.get("message", "")]
    if failed:
        w.append(f"{len(failed)} search call(s) failed; affected subquestions may be under-researched.")
    if skipped:
        w.append(f"{len(skipped)} search(es) were skipped because the run's search budget was exhausted.")
    if any("possible_injection" in s.flags for s in registry.values()):
        w.append("Some sources contained text resembling instructions to an AI system; it was treated as data only.")
    stale = sum("stale" in s.flags for s in registry.values())
    if stale:
        w.append(f"{stale} source(s) are older than the configured recency window.")
    undated = sum(s.published_at is None for s in registry.values())
    if undated:
        w.append(f"{undated} source(s) have no publication date from the provider; dates were not inferred.")
    return w


async def generate_report(*, brief: str, notes: list[str], sources: dict[str, dict], errors: list[dict],
                          conflicts: list[str] | None = None, gaps: list[str] | None = None) -> FinalReport:
    """Draft (or, with no evidence, state that nothing was found), then validate citations."""
    settings = get_settings()
    registry = {k: Source.model_validate(v) for k, v in (sources or {}).items()}
    is_fixture = any(s.is_fixture for s in registry.values()) or settings.offline
    warnings = collect_warnings(registry, errors or [])
    if not registry:
        body = ("# No evidence retrieved\n\nThe research run did not retrieve any sources, so no findings are reported.\n\n"
                "## Open questions\n\n- " + (brief or "The research question") + "\n")
        if errors:
            body += "\n## Errors\n\n" + "\n".join(f"- {e.get('stage')}: {e.get('message')}" for e in errors[:20])
        _, report = validate_and_render(body, {})
        md = body + "\n\n" + render_validation_section(report, warnings=warnings)
        return FinalReport(markdown=(FIXTURE_BANNER + "\n\n" + md) if is_fixture else md, citations=[],
                           validation=report, is_test_fixture_output=is_fixture, warnings=warnings)
    prompt = final_report_prompt.format(
        date=get_today_str(), max_words=settings.budgets.max_report_words, research_brief=brief,
        findings="\n\n---\n\n".join(notes), source_catalog=source_catalog(registry),
        conflicts="\n".join(conflicts or []) or "None identified.",
        gaps="\n".join((gaps or []) + [e["message"] for e in (errors or []) if e.get("stage") == "search"]) or "None identified.")
    draft = await get_model("writer", max_tokens=12000).ainvoke([SystemMessage(content=UNTRUSTED_POLICY), HumanMessage(content=prompt)])
    text = draft.content if isinstance(draft.content, str) else "".join(
        p.get("text", "") if isinstance(p, dict) else str(p) for p in draft.content)
    body, report = validate_and_render(text, registry)
    if report.unresolved_markers:
        warnings.append(f"{len(report.unresolved_markers)} citation marker(s) did not match any retrieved source and were removed: "
                        + ", ".join(sorted(set(report.unresolved_markers))[:10]))
    if report.factual_sentences and report.coverage < 0.8:
        warnings.append(f"Only {report.coverage:.0%} of factual sentences are cited; treat uncited statements as unsupported.")
    words = len(body.split())
    if words > settings.budgets.max_report_words * 1.3:
        warnings.append(f"Report is {words} words, above the {settings.budgets.max_report_words}-word target.")
    md = "\n\n".join([body.strip(), render_bibliography(report, registry), render_validation_section(report, warnings=warnings)])
    if is_fixture:
        md = FIXTURE_BANNER + "\n\n" + md
    return FinalReport(markdown=md, citations=report.resolved, validation=report,
                       is_test_fixture_output=is_fixture, warnings=warnings)
