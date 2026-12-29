"""Supervisor graph: an LLM lead delegates sub-topics to bounded researchers.

Graph: START -> supervisor -> supervisor_tools -> (supervisor | END)

Kept as a distinct entry point for open-ended delegation. Concurrency and the
number of supervisor iterations are enforced in code (not only in the prompt),
researcher failures are isolated (others' evidence is kept) and recorded.
"""

from __future__ import annotations

import asyncio
from typing import Literal

from langchain_core.messages import (
    HumanMessage,
    SystemMessage,
    ToolMessage,
    filter_messages,
)
from langgraph.graph import START, StateGraph
from langgraph.types import Command

from deep_research_from_scratch.budget import (
    merge_usage,
    remaining_searches,
    time_exhausted,
)
from deep_research_from_scratch.config import get_settings
from deep_research_from_scratch.errors import ConfigurationError
from deep_research_from_scratch.models import RunError
from deep_research_from_scratch.prompts import lead_researcher_prompt
from deep_research_from_scratch.providers.llm import get_model
from deep_research_from_scratch.research_agent import researcher_agent
from deep_research_from_scratch.sources import merge_sources
from deep_research_from_scratch.state_multi_agent_supervisor import (
    ConductResearch,
    ResearchComplete,
    SupervisorState,
)
from deep_research_from_scratch.utils import get_today_str, think_tool

supervisor_tools_list = [ConductResearch, ResearchComplete, think_tool]
EVIDENCE_KEYS = ("sources", "evidence", "errors", "usage", "raw_result_urls")


def get_notes_from_tool_calls(messages) -> list[str]:
    """Return compressed researcher findings stored in ToolMessages."""
    return [str(m.content) for m in filter_messages(messages, include_types="tool") if m.name == "ConductResearch"]


async def run_researchers(topics: list[str], *, usage) -> tuple[list[str], dict]:
    """Run researchers concurrently (bounded); return notes and merged evidence delta."""
    b = get_settings().budgets
    per = max(0, min(b.max_searches_per_researcher, remaining_searches(usage, b.max_search_calls) // max(1, len(topics))))
    results = await asyncio.gather(*(researcher_agent.ainvoke({
        "researcher_messages": [HumanMessage(content=t)], "research_topic": t, "search_allowance": per,
        "usage": dict(usage or {}),
    }) for t in topics), return_exceptions=True)
    notes: list[str] = []
    delta: dict = {"sources": {}, "evidence": [], "errors": [], "usage": {}, "raw_result_urls": [], "raw_notes": []}
    for topic, res in zip(topics, results):
        if isinstance(res, ConfigurationError):
            raise res
        if isinstance(res, BaseException):
            msg = f"researcher failed for topic {topic[:80]!r}: {type(res).__name__}: {res}"
            delta["errors"].append(RunError(stage="research", message=msg).model_dump())
            notes.append(f"RESEARCH FAILED: {msg}")
            continue
        notes.append(res.get("compressed_research", "RESEARCH FAILED: no output"))
        delta["sources"] = merge_sources(delta["sources"], res.get("sources"))
        delta["evidence"] += res.get("evidence", [])
        delta["errors"] += res.get("errors", [])
        delta["raw_result_urls"] += res.get("raw_result_urls", [])
        delta["raw_notes"] += res.get("raw_notes", [])
        sub_usage = dict(res.get("usage") or {})
        # Researcher usage included the baseline we passed in; subtract it.
        for k in ("search_calls", "model_calls", "failed_calls"):
            sub_usage[k] = sub_usage.get(k, 0) - (usage or {}).get(k, 0)
        sub_usage.pop("started_at", None)
        delta["usage"] = merge_usage(delta["usage"], sub_usage)
    return notes, delta


async def supervisor(state: SupervisorState) -> Command[Literal["supervisor_tools"]]:
    """Ask the lead model what to research next."""
    b = get_settings().budgets
    system = lead_researcher_prompt.format(date=get_today_str(), max_concurrent_research_units=b.max_concurrent_researchers,
                                           max_researcher_iterations=b.max_supervisor_iterations)
    model = get_model("supervisor").bind_tools(supervisor_tools_list)
    response = await model.ainvoke([SystemMessage(content=system)] + list(state.get("supervisor_messages", [])))
    return Command(goto="supervisor_tools", update={
        "supervisor_messages": [response],
        "research_iterations": state.get("research_iterations", 0) + 1,
        "usage": {"model_calls": 1},
    })


async def supervisor_tools(state: SupervisorState) -> Command[Literal["supervisor", "__end__"]]:
    """Execute supervisor tool calls within budgets."""
    b = get_settings().budgets
    messages = state.get("supervisor_messages", [])
    last = messages[-1]
    calls = getattr(last, "tool_calls", []) or []
    done = (state.get("research_iterations", 0) > b.max_supervisor_iterations or not calls
            or any(c["name"] == "ResearchComplete" for c in calls)
            or time_exhausted(state.get("usage"), b.max_run_seconds)
            or remaining_searches(state.get("usage"), b.max_search_calls) == 0)
    if done:
        return Command(goto="__end__", update={"notes": get_notes_from_tool_calls(messages),
                                         "research_brief": state.get("research_brief", "")})
    tool_messages: list[ToolMessage] = []
    research_calls = [c for c in calls if c["name"] == "ConductResearch"]
    allowed, refused = research_calls[:b.max_concurrent_researchers], research_calls[b.max_concurrent_researchers:]
    for c in calls:
        if c["name"] == "think_tool":
            tool_messages.append(ToolMessage(content=think_tool.invoke(c["args"]), name="think_tool", tool_call_id=c["id"]))
    for c in refused:
        tool_messages.append(ToolMessage(content="Not run: concurrency limit reached; delegate it next round if still needed.",
                                         name="ConductResearch", tool_call_id=c["id"]))
    update: dict = {}
    if allowed:
        notes, delta = await run_researchers([c["args"]["research_topic"] for c in allowed], usage=state.get("usage"))
        for c, note in zip(allowed, notes):
            tool_messages.append(ToolMessage(content=note, name="ConductResearch", tool_call_id=c["id"]))
        update.update(delta)
    update["supervisor_messages"] = tool_messages
    return Command(goto="supervisor", update=update)


supervisor_builder = StateGraph(SupervisorState)
supervisor_builder.add_node("supervisor", supervisor)
supervisor_builder.add_node("supervisor_tools", supervisor_tools)
supervisor_builder.add_edge(START, "supervisor")
supervisor_agent = supervisor_builder.compile()
