"""State definitions and schemas shared by the research graphs."""

from __future__ import annotations

import operator
from typing import Annotated, List, Sequence

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field
from typing_extensions import TypedDict

from deep_research_from_scratch.budget import Usage, merge_usage
from deep_research_from_scratch.sources import merge_sources


class EvidenceState(TypedDict, total=False):
    """Evidence fields shared by every research graph (merged across subgraphs)."""

    # Source registry keyed by stable source id (Source.model_dump()).
    sources: Annotated[dict[str, dict], merge_sources]
    # Verified excerpts (EvidenceItem.model_dump()).
    evidence: Annotated[list[dict], operator.add]
    # Recoverable errors (RunError.model_dump()); never silently dropped.
    errors: Annotated[list[dict], operator.add]
    # Budget counters.
    usage: Annotated[Usage, merge_usage]
    # Raw result URLs before dedup (for duplicate-rate metrics).
    raw_result_urls: Annotated[list[str], operator.add]


class ResearcherState(EvidenceState, total=False):
    """State for a single researcher loop."""

    researcher_messages: Annotated[Sequence[BaseMessage], add_messages]
    tool_call_iterations: int
    search_allowance: int
    research_topic: str
    compressed_research: str
    raw_notes: Annotated[List[str], operator.add]


class ResearcherOutputState(EvidenceState, total=False):
    """Output of a researcher: compressed notes plus structured evidence."""

    compressed_research: str
    raw_notes: Annotated[List[str], operator.add]
    researcher_messages: Annotated[Sequence[BaseMessage], add_messages]


class ClarifyWithUser(BaseModel):
    """Schema for user clarification decisions during scoping phase."""

    need_clarification: bool = Field(description="Whether the user needs to be asked a clarifying question.")
    question: str = Field(description="A question to ask the user to clarify the report scope")
    verification: str = Field(description="Message confirming research will start.")


class ResearchQuestion(BaseModel):
    """Schema for research brief generation."""

    research_brief: str = Field(description="A research question that will be used to guide the research.")


class Summary(BaseModel):
    """Evidence extracted from one page. Excerpts must be verbatim."""

    summary: str = Field(description="Concise summary of what this page says relevant to the query.")
    key_excerpts: list[str] = Field(default_factory=list, description="Up to 5 VERBATIM quotes copied exactly from the page.")
