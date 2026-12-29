"""State definitions for scoping and the full research workflow."""

from __future__ import annotations

import operator
from typing import Annotated, Sequence

from langchain_core.messages import BaseMessage
from langgraph.graph import MessagesState
from langgraph.graph.message import add_messages

from deep_research_from_scratch.state_research import (  # noqa: F401  (re-exported)
    ClarifyWithUser,
    EvidenceState,
    ResearchQuestion,
)


class AgentInputState(MessagesState):
    """Input state for the full agent - only contains messages from user input."""


class AgentState(MessagesState, EvidenceState, total=False):
    """Main state for the full research system.

    Stage transitions: clarify -> brief (plan) -> [review] -> supervisor ->
    assess_gaps -> [followup] -> write_report -> END. ``stage`` records the
    last completed stage so Studio/UI clients can show real progress.
    """

    stage: str
    research_brief: str | None
    subquestions: list[str]
    supervisor_messages: Annotated[Sequence[BaseMessage], add_messages]
    raw_notes: Annotated[list[str], operator.add]
    notes: Annotated[list[str], operator.add]
    gaps: list[str]
    conflicts: list[str]
    final_report: str
    report: dict  # FinalReport.model_dump()
