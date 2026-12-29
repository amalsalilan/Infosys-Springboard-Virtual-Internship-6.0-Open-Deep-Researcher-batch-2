"""Research agent: a bounded LLM ↔ tool loop that records structured evidence.

Graph: START -> llm_call -> (tool_node -> llm_call)* -> compress_research -> END

The loop stops when the model stops calling tools, when the per-researcher
loop budget or search allowance is used up, or when the run time budget is
exhausted. ``build_researcher`` is reused by the MCP variant with a different
tool executor so both share budgets, untrusted-content handling and output.
"""

from __future__ import annotations

from typing import Awaitable, Callable, Literal

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from deep_research_from_scratch.budget import time_exhausted
from deep_research_from_scratch.config import get_settings
from deep_research_from_scratch.prompts import (
    compress_research_human_message,
    compress_research_system_prompt,
    research_agent_prompt,
    research_runtime_rules,
)
from deep_research_from_scratch.providers.llm import get_model
from deep_research_from_scratch.research_core import execute_searches
from deep_research_from_scratch.safety import UNTRUSTED_POLICY
from deep_research_from_scratch.state_research import (
    ResearcherOutputState,
    ResearcherState,
)
from deep_research_from_scratch.utils import get_today_str, tavily_search, think_tool

ToolExecutor = Callable[[ResearcherState, list[dict]], Awaitable[dict]]


def _searches_used(state: ResearcherState) -> int:
    return sum(1 for m in state.get("researcher_messages", [])
               if isinstance(m, ToolMessage) and m.name == "tavily_search")


def _allowance_left(state: ResearcherState) -> int:
    b = get_settings().budgets
    allowance = state.get("search_allowance", b.max_searches_per_researcher)
    return max(0, allowance - _searches_used(state))


async def web_tool_executor(state: ResearcherState, tool_calls: list[dict]) -> dict:
    """Execute tavily_search/think_tool calls; reject anything else."""
    settings = get_settings()
    search_calls = [tc for tc in tool_calls if tc["name"] == "tavily_search"]
    queries = [str(tc["args"].get("query", ""))[:400] for tc in search_calls]
    update: dict = {}
    by_id: dict[str, str] = {}
    if search_calls:
        result = await execute_searches(queries, settings=settings, usage=state.get("usage"),
                                        allowance=_allowance_left(state))
        for tc, text in zip(search_calls, result.pop("tool_texts")):
            by_id[tc["id"]] = text
        update.update(result)
    messages = []
    for tc in tool_calls:
        if tc["name"] == "tavily_search":
            content = by_id[tc["id"]]
        elif tc["name"] == "think_tool":
            content = think_tool.invoke(tc["args"])
        else:
            content = f"Tool {tc['name']!r} is not available to this agent."
        messages.append(ToolMessage(content=content, name=tc["name"], tool_call_id=tc["id"]))
    update["researcher_messages"] = messages
    return update


async def _web_tools(_state: ResearcherState) -> list:
    return [tavily_search, think_tool]


def _web_prompt(state: ResearcherState) -> str:
    return (research_agent_prompt.replace("{date}", get_today_str()) + "\n" + UNTRUSTED_POLICY
            + research_runtime_rules.format(search_allowance=_allowance_left(state)))


def build_researcher(*, tools: Callable[[ResearcherState], Awaitable[list]], executor: ToolExecutor,
                     system_prompt: Callable[[ResearcherState], str]):
    """Compile a bounded researcher graph around a tool set."""

    async def llm_call(state: ResearcherState) -> dict:
        model = get_model("research").bind_tools(await tools(state))
        response = await model.ainvoke([SystemMessage(content=system_prompt(state))] + list(state["researcher_messages"]))
        return {
            "researcher_messages": [response],
            "tool_call_iterations": state.get("tool_call_iterations", 0) + 1,
            "usage": {"model_calls": 1},
        }

    async def tool_node(state: ResearcherState) -> dict:
        return await executor(state, getattr(state["researcher_messages"][-1], "tool_calls", []))

    def should_continue(state: ResearcherState) -> Literal["tool_node", "compress_research"]:
        last = state["researcher_messages"][-1]
        b = get_settings().budgets
        if (getattr(last, "tool_calls", None)
                and state.get("tool_call_iterations", 0) < b.max_researcher_loops
                and not time_exhausted(state.get("usage"), b.max_run_seconds)):
            return "tool_node"
        return "compress_research"

    async def compress_research(state: ResearcherState) -> dict:
        messages = list(state.get("researcher_messages", []))
        tool_texts = [str(m.content) for m in messages if isinstance(m, ToolMessage) and m.name != "think_tool"]
        final_ai = [str(m.content) for m in messages if isinstance(m, AIMessage) and not m.tool_calls and m.content]
        topic = state.get("research_topic") or (str(messages[0].content) if messages else "")
        if not state.get("sources"):
            # Nothing retrieved: never let a model "summarise" an empty or failed search.
            failures = "\n".join(t for t in tool_texts if t.startswith(("SEARCH FAILED", "SEARCH NOT RUN", "No results"))) or "No searches were run."
            note = f"NO EVIDENCE RETRIEVED for topic: {topic}\n{failures}"
            return {"compressed_research": note, "raw_notes": [note]}
        findings = "\n\n".join(tool_texts + final_ai)
        response = await get_model("compress", max_tokens=8000).ainvoke([
            SystemMessage(content=compress_research_system_prompt.format(date=get_today_str()) + "\n" + UNTRUSTED_POLICY),
            HumanMessage(content=f"<Research transcript>\n{findings}\n</Research transcript>\n\n"
                                 + compress_research_human_message.format(research_topic=topic)),
        ])
        return {"compressed_research": str(response.content), "raw_notes": [findings], "usage": {"model_calls": 1}}

    builder = StateGraph(ResearcherState, output_schema=ResearcherOutputState)
    builder.add_node("llm_call", llm_call)
    builder.add_node("tool_node", tool_node)
    builder.add_node("compress_research", compress_research)
    builder.add_edge(START, "llm_call")
    builder.add_conditional_edges("llm_call", should_continue, ["tool_node", "compress_research"])
    builder.add_edge("tool_node", "llm_call")
    builder.add_edge("compress_research", END)
    return builder.compile()


researcher_agent = build_researcher(tools=_web_tools, executor=web_tool_executor, system_prompt=_web_prompt)
