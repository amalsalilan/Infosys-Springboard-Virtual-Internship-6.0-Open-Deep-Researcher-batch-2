"""Typed models for requests, runs, sources, evidence, citations and reports.

These pydantic models are the shared contract between graphs. Graph state
stores them as plain dicts (``model_dump``) so LangGraph checkpoints stay
JSON-serialisable; use ``Source.model_validate`` to get typed objects back.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field


def utcnow_iso() -> str:
    """Return the current UTC time as ISO-8601."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class ResearchRequest(BaseModel):
    """What the user asked for."""

    question: str
    max_source_age_days: int | None = None
    allowed_domains: list[str] = Field(default_factory=list)
    blocked_domains: list[str] = Field(default_factory=list)


class ResearchPlan(BaseModel):
    """Structured brief and focused subquestions (user-reviewable)."""

    brief: str = Field(description="One-paragraph research brief preserving every user constraint.")
    subquestions: list[str] = Field(
        description="2-5 focused, independently searchable subquestions.",
        default_factory=list,
    )


class Source(BaseModel):
    """A normalised retrieved source. ``id`` is stable for the canonical URL."""

    id: str
    url: str
    canonical_url: str
    title: str
    publisher: str
    retrieved_at: str
    published_at: str | None = None  # only when the provider returned one
    snippet: str = ""
    content: str = ""                # untrusted, truncated page text
    query: str = ""
    score: float = 0.0
    provider: str = "tavily"
    is_fixture: bool = False         # True only in offline TEST mode
    flags: list[str] = Field(default_factory=list)  # e.g. "possible_injection", "stale", "no_content"


class EvidenceItem(BaseModel):
    """An excerpt from a source that supports a claim."""

    source_id: str
    excerpt: str
    claim: str = ""
    subquestion: str = ""


class Finding(BaseModel):
    """A synthesised statement linked to evidence."""

    statement: str
    source_ids: list[str]
    kind: Literal["evidence", "synthesis", "open_question"] = "evidence"


class GapAssessment(BaseModel):
    """Coverage gaps and conflicts found after the first research pass."""

    gaps: list[str] = Field(default_factory=list, description="Specific unanswered aspects of the brief.")
    conflicts: list[str] = Field(default_factory=list, description="Claims where sources disagree, naming the source ids.")
    followup_queries: list[str] = Field(default_factory=list, description="Search queries that would close the gaps.")


class Citation(BaseModel):
    """A resolved citation in the final report."""

    number: int
    source_id: str
    url: str
    title: str
    publisher: str
    published_at: str | None = None
    retrieved_at: str
    excerpt: str = ""


class CitationReport(BaseModel):
    """Result of validating a report's citations."""

    resolved: list[Citation] = Field(default_factory=list)
    unresolved_markers: list[str] = Field(default_factory=list)
    uncited_sentences: int = 0
    factual_sentences: int = 0
    unused_sources: list[str] = Field(default_factory=list)

    @property
    def coverage(self) -> float:
        """Fraction of factual sentences that carry at least one citation."""
        if not self.factual_sentences:
            return 0.0
        return 1 - self.uncited_sentences / self.factual_sentences

    @property
    def resolution_rate(self) -> float:
        """Fraction of citation markers that resolve to a real source."""
        total = len(self.resolved) + len(self.unresolved_markers)
        return 1.0 if total == 0 else len(self.resolved) / total


class RunError(BaseModel):
    """A recoverable error recorded in state (never swallowed)."""

    stage: str
    provider: str | None = None
    message: str
    retryable: bool = False
    at: str = Field(default_factory=utcnow_iso)


class FinalReport(BaseModel):
    """The final deliverable."""

    markdown: str
    citations: list[Citation]
    validation: CitationReport
    is_test_fixture_output: bool = False
    warnings: list[str] = Field(default_factory=list)
