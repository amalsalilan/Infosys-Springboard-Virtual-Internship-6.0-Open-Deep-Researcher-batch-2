"""Deterministic fake models for TESTS and OFFLINE EVALUATION only.

These rule-based stand-ins exercise the real graph wiring, budgets, source
handling and citation validation without network access. Their "reports" are
mechanical restatements of fixture snippets: they are not research and say
nothing about model quality. Install with ``install_fixture_models()``.
"""

from __future__ import annotations

import itertools
import re
from typing import Any, Callable

from langchain_core.messages import AIMessage, BaseMessage, ToolMessage

from deep_research_from_scratch.models import GapAssessment, ResearchPlan
from deep_research_from_scratch.providers.llm import set_model_override
from deep_research_from_scratch.state_research import ClarifyWithUser, Summary

_ids = itertools.count(1)


def _text(messages: list[BaseMessage]) -> str:
    return "\n".join(str(m.content) for m in messages)


class FakeModel:
    """Minimal chat-model double: ``bind_tools``, ``with_structured_output``, ``ainvoke``."""

    def __init__(self, respond: Callable[[list[BaseMessage]], Any], structured: Callable[[type, list[BaseMessage]], Any] | None = None):
        """``respond`` builds AIMessages; ``structured`` builds schema instances."""
        self.respond = respond
        self.structured = structured
        self.calls = 0
        self._schema: type | None = None

    def bind_tools(self, _tools):
        """Return self (tools are implied by the response function)."""
        return self

    def with_structured_output(self, schema):
        """Return a copy that produces ``schema`` instances."""
        clone = FakeModel(self.respond, self.structured)
        clone._schema = schema
        clone._parent = self  # type: ignore[attr-defined]
        return clone

    async def ainvoke(self, messages, *_a, **_k):
        """Produce the next response."""
        parent = getattr(self, "_parent", self)
        parent.calls += 1
        if self._schema is not None:
            if self.structured is None:
                raise RuntimeError("no structured responder")
            return self.structured(self._schema, messages)
        return self.respond(messages)

    def invoke(self, messages, *a, **k):  # pragma: no cover - sync path unused
        """Sync variant (unused by graphs)."""
        import asyncio

        return asyncio.run(self.ainvoke(messages, *a, **k))


def _first_line(s: str) -> str:
    return s.strip().splitlines()[0][:200] if s.strip() else ""


def research_responder(messages):
    """Search once for the task text, then stop."""
    if any(isinstance(m, ToolMessage) for m in messages):
        return AIMessage(content="Research complete.")
    human = [m for m in messages if m.type == "human"]
    q = _first_line(str(human[-1].content)) if human else "query"
    return AIMessage(content="", tool_calls=[{"name": "tavily_search", "args": {"query": q}, "id": f"call_{next(_ids)}"}])


def compress_responder(messages):
    """Echo the transcript (keeps source ids intact)."""
    return AIMessage(content=str(messages[-1].content))


def writer_responder(messages, *, extra_bad_id: bool = False):
    """Write one cited sentence per catalogued source, plus required sections."""
    prompt = _text(messages)
    catalog = re.search(r"<Available source ids>\n(.*?)\n</Available source ids>", prompt, re.S)
    lines = []
    for line in (catalog.group(1).splitlines() if catalog else []):
        m = re.match(r"\[(S[0-9a-f]{8})\] (.*?) — ", line)
        if m:
            lines.append(f"The source titled {m.group(2)} reports evidence relevant to this question [{m.group(1)}].")
    if extra_bad_id:
        lines.append("This sentence cites a source that was never retrieved [Sdeadbeef].")
    conflicts = re.search(r"<Known conflicts>\n(.*?)\n</Known conflicts>", prompt, re.S)
    body = "# Fixture report\n\n## Summary\n\n" + " ".join(lines) + "\n\n## Disagreements and uncertainty\n\n"
    body += (conflicts.group(1).strip() if conflicts else "None identified.") + "\n\n## Open questions\n\n- Not assessed by the fixture writer.\n"
    return AIMessage(content=body)


def structured_responder(schema, messages, *, gaps: GapAssessment | None = None):
    """Build structured outputs deterministically."""
    text = _text(messages)
    if schema is ClarifyWithUser:
        return ClarifyWithUser(need_clarification=False, question="", verification="Starting research.")
    if schema is ResearchPlan:
        msgs = re.search(r"<Messages>\n(.*?)\n</Messages>", text, re.S)
        q = _first_line(msgs.group(1)).removeprefix("Human: ") if msgs else "question"
        return ResearchPlan(brief=q, subquestions=[q])
    if schema is Summary:
        body = re.search(r"<untrusted_source[^>]*>\n(.*?)\n</untrusted_source>", text, re.S)
        content = body.group(1) if body else ""
        first = re.split(r"(?<=[.!?])\s", content.strip(), maxsplit=1)[0]
        return Summary(summary=content[:300], key_excerpts=[first, "This quote was invented and is not on the page."])
    if schema is GapAssessment:
        return gaps or GapAssessment()
    raise TypeError(f"unsupported schema {schema}")


def install_fixture_models(*, gaps: GapAssessment | None = None, extra_bad_id: bool = False) -> dict[str, FakeModel]:
    """Register fake models for every role and return them (for call counting)."""
    structured = lambda schema, msgs: structured_responder(schema, msgs, gaps=gaps)  # noqa: E731
    models = {
        "scope": FakeModel(lambda m: AIMessage(content=""), structured),
        "research": FakeModel(research_responder),
        "summarize": FakeModel(lambda m: AIMessage(content=""), structured),
        "compress": FakeModel(compress_responder),
        "supervisor": FakeModel(_supervisor_responder, structured),
        "writer": FakeModel(lambda m: writer_responder(m, extra_bad_id=extra_bad_id)),
    }
    for role, model in models.items():
        set_model_override(role, model)
    return models


def _supervisor_responder(messages):
    if any(isinstance(m, ToolMessage) and m.name == "ConductResearch" for m in messages):
        return AIMessage(content="", tool_calls=[{"name": "ResearchComplete", "args": {}, "id": f"call_{next(_ids)}"}])
    human = [m for m in messages if m.type == "human"]
    topic = str(human[-1].content) if human else "topic"
    return AIMessage(content="", tool_calls=[{"name": "ConductResearch", "args": {"research_topic": topic}, "id": f"call_{next(_ids)}"}])
