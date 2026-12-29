"""Full research workflow with explicit, checkpointed stages.

    START -> clarify_with_user -> write_research_brief -> review_plan
          -> research_subquestion x N (parallel via Send, bounded)
          -> assess_gaps -> [research_subquestion x M follow-ups] -> write_report -> END

Each researcher runs as its own task in a LangGraph super-step, so when one
fails or the run is cancelled, completed tasks' evidence is already written to
the checkpoint. ``review_plan`` pauses with ``interrupt`` when
ODR_REVIEW_BRIEF=true so the user can edit the brief/subquestions.
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from deep_research_from_scratch.budget import remaining_searches, time_exhausted
from deep_research_from_scratch.config import get_settings
from deep_research_from_scratch.errors import ConfigurationError
from deep_research_from_scratch.models import GapAssessment, RunError
from deep_research_from_scratch.prompts import gap_assessment_prompt
from deep_research_from_scratch.providers.llm import get_model, validate_configuration
from deep_research_from_scratch.report import generate_report
from deep_research_from_scratch.research_agent import researcher_agent
from deep_research_from_scratch.research_agent_scope import (
    clarify_with_user,
    write_research_brief,
)
from deep_research_from_scratch.research_core import start_usage
from deep_research_from_scratch.state_scope import AgentInputState, AgentState
from deep_research_from_scratch.utils import get_today_str


async def start_run(state: AgentState) -> dict:
    """Validate configuration before any provider call and start the run clock."""
    validate_configuration()
    return {"usage": start_usage(), "stage": "started", "gaps": None, "conflicts": None, "followup_queries": []}


def review_plan(state: AgentState) -> dict:
    """Optionally pause for the user to approve or edit the plan.

    Resume with ``Command(resume=True)`` to approve, or with
    ``{"brief": "...", "subquestions": [...]}`` to replace them.
    """
    if not get_settings().review_brief:
        return {"stage": "plan_approved"}
    answer: Any = interrupt({"brief": state.get("research_brief"), "subquestions": state.get("subquestions", []),
                             "instructions": "Resume with true to approve, or {brief, subquestions} to edit."})
    update: dict = {"stage": "plan_approved"}
    if isinstance(answer, dict):
        b = get_settings().budgets
        if isinstance(answer.get("brief"), str) and answer["brief"].strip():
            update["research_brief"] = answer["brief"].strip()
        subqs = answer.get("subquestions")
        if isinstance(subqs, list):
            update["subquestions"] = [str(q).strip() for q in subqs if str(q).strip()][:b.max_concurrent_researchers]
    elif answer is False:
        update["stage"] = "plan_rejected"
    return update


def _fan_out(topics: list[str], state: AgentState, stage: str) -> list[Send]:
    b = get_settings().budgets
    left = remaining_searches(state.get("usage"), b.max_search_calls)
    topics = topics[:b.max_concurrent_researchers]
    per = min(b.max_searches_per_researcher, left // max(1, len(topics)))
    brief = state.get("research_brief", "")
    return [Send("research_subquestion", {"topic": t, "brief": brief, "allowance": per, "stage": stage}) for t in topics]


def route_after_review(state: AgentState):
    """Dispatch one researcher per subquestion (or stop if the plan was rejected)."""
    if state.get("stage") == "plan_rejected":
        return END
    return _fan_out(state.get("subquestions") or [state.get("research_brief") or ""], state, "initial")


async def research_subquestion(task: dict) -> dict:
    """Run one bounded researcher and return only its evidence delta."""
    topic = f"{task['topic']}\n\n(Context — overall brief: {task['brief']})"
    if task["allowance"] <= 0:
        err = RunError(stage="search", message=f"search budget exhausted; subquestion not researched: {task['topic']!r}")
        return {"errors": [err.model_dump()], "notes": [f"NOT RESEARCHED (budget): {task['topic']}"]}
    try:
        res = await researcher_agent.ainvoke({"researcher_messages": [HumanMessage(content=topic)],
                                              "research_topic": task["topic"], "search_allowance": task["allowance"]})
    except ConfigurationError:
        raise
    except Exception as exc:
        err = RunError(stage="research", message=f"researcher failed for {task['topic']!r}: {type(exc).__name__}: {exc}")
        return {"errors": [err.model_dump()], "notes": [f"RESEARCH FAILED: {task['topic']}"]}
    usage = dict(res.get("usage") or {})
    usage.pop("started_at", None)
    return {
        "sources": res.get("sources", {}), "evidence": res.get("evidence", []), "errors": res.get("errors", []),
        "raw_result_urls": res.get("raw_result_urls", []), "usage": usage,
        "notes": [f"### Subquestion ({task['stage']}): {task['topic']}\n{res.get('compressed_research', '')}"],
        "raw_notes": res.get("raw_notes", []),
    }


async def assess_gaps(state: FullState) -> dict:
    """Find gaps/conflicts once, after the initial pass (bounded follow-ups)."""
    if state.get("stage") == "followup_done" or state.get("gaps") is not None:
        return {"stage": "followup_done"}
    b = get_settings().budgets
    if (not state.get("sources") or b.max_followup_queries == 0 or time_exhausted(state.get("usage"), b.max_run_seconds)
            or remaining_searches(state.get("usage"), b.max_search_calls) == 0):
        return {"gaps": [], "conflicts": [], "stage": "gaps_assessed"}
    model = get_model("supervisor").with_structured_output(GapAssessment)
    try:
        result: GapAssessment = await model.ainvoke([HumanMessage(content=gap_assessment_prompt.format(
            date=get_today_str(), brief=state.get("research_brief", ""), subquestions="\n".join(state.get("subquestions", [])),
            findings="\n\n".join(state.get("notes", [])),
            errors="\n".join(e["message"] for e in state.get("errors", []) if e.get("stage") == "search") or "None",
            max_followups=b.max_followup_queries))])
    except Exception as exc:
        err = RunError(stage="assess_gaps", provider="llm", message=f"gap assessment failed: {type(exc).__name__}")
        return {"gaps": [], "conflicts": [], "errors": [err.model_dump()], "stage": "gaps_assessed"}
    return {"gaps": result.gaps, "conflicts": result.conflicts, "followup_queries": result.followup_queries[:b.max_followup_queries],
            "stage": "gaps_assessed", "usage": {"model_calls": 1}}


def route_after_gaps(state: FullState):
    """Run follow-up research tied to explicit gaps, at most once."""
    queries = state.get("followup_queries") or []
    if state.get("stage") == "gaps_assessed" and queries:
        return _fan_out(queries, state, "followup")
    return "write_report"


async def write_report(state: AgentState) -> dict:
    """Draft and validate the final report."""
    report = await generate_report(brief=state.get("research_brief") or "", notes=state.get("notes", []),
                                   sources=state.get("sources", {}), errors=state.get("errors", []),
                                   conflicts=state.get("conflicts"), gaps=state.get("gaps"))
    return {"final_report": report.markdown, "report": report.model_dump(), "stage": "complete",
            "messages": [AIMessage(content=report.markdown)], "usage": {"model_calls": 1 if report.citations or state.get("sources") else 0}}


class FullState(AgentState, total=False):
    """AgentState plus follow-up bookkeeping."""

    followup_queries: list[str]


builder = StateGraph(FullState, input_schema=AgentInputState)
builder.add_node("start_run", start_run)
builder.add_node("clarify_with_user", clarify_with_user)
builder.add_node("write_research_brief", write_research_brief)
builder.add_node("review_plan", review_plan)
builder.add_node("research_subquestion", research_subquestion)  # type: ignore[arg-type]  # Send payload, not state
builder.add_node("assess_gaps", assess_gaps)
builder.add_node("write_report", write_report)
builder.add_edge(START, "start_run")
builder.add_edge("start_run", "clarify_with_user")
builder.add_edge("write_research_brief", "review_plan")
builder.add_conditional_edges("review_plan", route_after_review, ["research_subquestion", END])
builder.add_edge("research_subquestion", "assess_gaps")
builder.add_conditional_edges("assess_gaps", route_after_gaps, ["research_subquestion", "write_report"])
builder.add_edge("write_report", END)

agent = builder.compile()
