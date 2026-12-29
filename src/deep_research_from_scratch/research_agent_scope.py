"""Scoping: clarify the request, then produce a reviewable research plan.

Graph: START -> clarify_with_user -> (END with a question | write_research_brief -> END)
"""

from __future__ import annotations

from typing import Literal

from langchain_core.messages import AIMessage, HumanMessage, get_buffer_string
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from deep_research_from_scratch.config import get_settings
from deep_research_from_scratch.models import ResearchPlan
from deep_research_from_scratch.prompts import (
    clarify_with_user_instructions,
    plan_research_prompt,
)
from deep_research_from_scratch.providers.llm import get_model
from deep_research_from_scratch.state_scope import (
    AgentInputState,
    AgentState,
    ClarifyWithUser,
)
from deep_research_from_scratch.utils import get_today_str


async def clarify_with_user(state: AgentState) -> Command[Literal["write_research_brief", "__end__"]]:
    """Ask one clarifying question if the request is ambiguous, otherwise proceed."""
    model = get_model("scope").with_structured_output(ClarifyWithUser)
    response = await model.ainvoke([HumanMessage(content=clarify_with_user_instructions.format(
        messages=get_buffer_string(messages=state["messages"]), date=get_today_str()))])
    if response.need_clarification:
        return Command(goto="__end__", update={"messages": [AIMessage(content=response.question)], "stage": "awaiting_clarification"})
    return Command(goto="write_research_brief", update={"messages": [AIMessage(content=response.verification)],
                                                        "usage": {"model_calls": 1}})


async def write_research_brief(state: AgentState) -> dict:
    """Generate the brief and bounded subquestions."""
    b = get_settings().budgets
    model = get_model("scope").with_structured_output(ResearchPlan)
    plan: ResearchPlan = await model.ainvoke([HumanMessage(content=plan_research_prompt.format(
        messages=get_buffer_string(state.get("messages", [])), date=get_today_str(),
        max_subquestions=b.max_concurrent_researchers))])
    subqs = [q.strip() for q in plan.subquestions if q.strip()][:b.max_concurrent_researchers] or [plan.brief]
    return {
        "research_brief": plan.brief,
        "subquestions": subqs,
        "supervisor_messages": [HumanMessage(content=plan.brief)],
        "stage": "planned",
        "usage": {"model_calls": 1},
    }


deep_researcher_builder = StateGraph(AgentState, input_schema=AgentInputState)
deep_researcher_builder.add_node("clarify_with_user", clarify_with_user)
deep_researcher_builder.add_node("write_research_brief", write_research_brief)
deep_researcher_builder.add_edge(START, "clarify_with_user")
deep_researcher_builder.add_edge("write_research_brief", END)
scope_research = deep_researcher_builder.compile()
