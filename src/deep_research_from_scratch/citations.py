"""Citation validation and deterministic bibliography assembly.

The writer model cites sources with their registry ids, e.g. ``[S1a2b3c4d]``.
After drafting we:

1. find every marker, keep the ones that resolve to the source registry and
   record the ones that do not (they are removed from the text and reported);
2. renumber resolved ids to ``[1]``, ``[2]`` ... in order of first use;
3. build the bibliography *from the registry* (never from model output), so
   titles, URLs and dates are exactly what the provider returned;
4. measure citation coverage: the share of factual sentences (outside
   headings, the open-questions section and the bibliography) with a marker.

Coverage is a structural metric. It says a sentence points at a source, not
that the source supports it — see ``evals/README.md`` for the review method.
"""

from __future__ import annotations

import re

from deep_research_from_scratch.models import Citation, CitationReport, Source

MARKER_RE = re.compile(r"\[(S[0-9a-f]{8}(?:\s*,\s*S[0-9a-f]{8})*)\]")
ANY_BRACKET_ID_RE = re.compile(r"\[(S[0-9A-Za-z]{2,12}(?:\s*,\s*S[0-9A-Za-z]{2,12})*)\]")
_NON_FACTUAL_HEADINGS = re.compile(r"^#+\s*(open questions|sources|bibliography|references|method|limitations|about this report)", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")


def _excerpt(src: Source, n: int = 280) -> str:
    text = (src.snippet or src.content or "").strip().replace("\n", " ")
    return text[:n] + ("…" if len(text) > n else "")


def _factual_sentences(markdown: str) -> list[str]:
    sentences: list[str] = []
    skip = False
    for line in markdown.splitlines():
        s = line.strip()
        if s.startswith("#"):
            skip = bool(_NON_FACTUAL_HEADINGS.match(s))
            continue
        if skip or not s or s.startswith(("|---", "> **Note", "---")):
            continue
        s = s.lstrip("-*0123456789. ").strip()
        for sent in _SENT_SPLIT.split(s):
            if len(sent.split()) >= 6:  # ignore fragments / labels
                sentences.append(sent)
    return sentences


def validate_and_render(draft: str, registry: dict[str, Source]) -> tuple[str, CitationReport]:
    """Resolve, renumber and audit citations; return rendered markdown and report."""
    order: list[str] = []
    unresolved: list[str] = []

    def repl(m: re.Match) -> str:
        ids = [i.strip() for i in m.group(1).split(",")]
        nums = []
        for sid in ids:
            if sid in registry:
                if sid not in order:
                    order.append(sid)
                nums.append(order.index(sid) + 1)
            else:
                unresolved.append(sid)
        return "".join(f"[{n}]" for n in sorted(set(nums)))

    body = ANY_BRACKET_ID_RE.sub(repl, draft)
    report = CitationReport(unresolved_markers=unresolved)
    for i, sid in enumerate(order, 1):
        s = registry[sid]
        report.resolved.append(Citation(
            number=i, source_id=sid, url=s.url, title=s.title, publisher=s.publisher,
            published_at=s.published_at, retrieved_at=s.retrieved_at, excerpt=_excerpt(s)))
    facts = _factual_sentences(body)
    report.factual_sentences = len(facts)
    report.uncited_sentences = sum(1 for f in facts if not re.search(r"\[\d+\]", f))
    report.unused_sources = [sid for sid in registry if sid not in order]
    return body, report


def render_bibliography(report: CitationReport, registry: dict[str, Source]) -> str:
    """Bibliography built only from registry metadata."""
    lines = ["## Sources", ""]
    for c in report.resolved:
        s = registry[c.source_id]
        date = f", published {c.published_at}" if c.published_at else ", publication date not provided"
        notes = [f for f in s.flags if f in {"stale", "no_content", "possible_injection", "truncated", "test_fixture"}]
        note = f" — flags: {', '.join(notes)}" if notes else ""
        lines.append(f"[{c.number}] {c.title} — {c.publisher}{date}; retrieved {c.retrieved_at}. <{c.url}>{note}")
    if not report.resolved:
        lines.append("_No sources were cited._")
    return "\n".join(lines)


def render_validation_section(report: CitationReport, *, warnings: list[str]) -> str:
    """Human-readable audit appended to every report."""
    lines = ["## About this report", ""]
    lines.append(f"- Citation markers resolved: {len(report.resolved)} source(s); "
                 f"unresolved markers removed: {len(report.unresolved_markers)}.")
    if report.factual_sentences:
        lines.append(f"- Citation coverage: {report.coverage:.0%} of {report.factual_sentences} "
                     "factual sentences carry a citation (structural check; it does not prove the source supports the claim).")
    for w in warnings:
        lines.append(f"- ⚠️ {w}")
    return "\n".join(lines)
