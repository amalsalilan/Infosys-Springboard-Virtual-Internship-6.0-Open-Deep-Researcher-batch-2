"""Research agent over local documents via an MCP filesystem server.

Least privilege: the MCP server is rooted at ``files/`` (or ``ODR_MCP_FILES_DIR``)
and only an explicit allowlist of READ-ONLY tools is bound to the model
(write/move/edit/create tools the server offers are never exposed). Tool
outputs are untrusted, size-limited and time-limited, and each file read is
registered as a source (``mcp://filesystem/<path>``) so citations resolve.
"""

from __future__ import annotations

import asyncio
import os
import platform

from langchain_core.messages import ToolMessage

from deep_research_from_scratch.config import get_settings
from deep_research_from_scratch.models import RunError, Source, utcnow_iso
from deep_research_from_scratch.prompts import (
    research_agent_prompt_with_mcp,
    research_runtime_rules,
)
from deep_research_from_scratch.research_agent import build_researcher
from deep_research_from_scratch.safety import (
    UNTRUSTED_POLICY,
    inspect_untrusted,
    wrap_untrusted,
)
from deep_research_from_scratch.sources import source_id_for
from deep_research_from_scratch.state_research import ResearcherState
from deep_research_from_scratch.utils import (
    convert_path_for_mcp,
    get_current_dir,
    get_today_str,
    think_tool,
)

READ_ONLY_MCP_TOOLS = frozenset({
    "read_file", "read_text_file", "read_multiple_files", "list_directory",
    "list_allowed_directories", "search_files", "get_file_info", "directory_tree",
})
MCP_TOOL_TIMEOUT_S = 20

files_path = convert_path_for_mcp(get_current_dir() / "files") if not os.getenv("ODR_MCP_FILES_DIR") else os.environ["ODR_MCP_FILES_DIR"]
if platform.system() == "Linux" and "microsoft" in platform.release().lower():
    mcp_command, mcp_args = "cmd.exe", ["/c", "npx", "-y", "@modelcontextprotocol/server-filesystem", files_path]
else:
    mcp_command, mcp_args = "npx", ["-y", "@modelcontextprotocol/server-filesystem", files_path]

mcp_config = {"filesystem": {"command": mcp_command, "args": mcp_args, "transport": "stdio"}}
_client = None


def get_mcp_client():
    """Get or initialise the MCP client lazily (LangGraph Platform friendly)."""
    global _client
    if _client is None:
        from langchain_mcp_adapters.client import MultiServerMCPClient

        _client = MultiServerMCPClient(mcp_config)
    return _client


def filter_read_only(tools: list) -> list:
    """Keep only allowlisted read-only MCP tools."""
    return [t for t in tools if t.name in READ_ONLY_MCP_TOOLS]


async def _mcp_tools(_state: ResearcherState) -> list:
    return filter_read_only(await get_mcp_client().get_tools()) + [think_tool]


def _file_source(path: str, text: str, max_chars: int) -> Source:
    canonical = f"mcp://filesystem/{path.replace(os.sep, '/').lstrip('/')}"
    return Source(id=source_id_for(canonical), url=canonical, canonical_url=canonical,
                  title=os.path.basename(path) or path, publisher="local files (MCP)",
                  retrieved_at=utcnow_iso(), snippet=text[:500], content=text[:max_chars],
                  provider="mcp-filesystem", flags=inspect_untrusted(text))


async def mcp_tool_executor(state: ResearcherState, tool_calls: list[dict]) -> dict:
    """Execute allowlisted MCP tools with timeouts and untrusted wrapping."""
    b = get_settings().budgets
    tools = {t.name: t for t in await _mcp_tools(state)}
    messages, sources, errors = [], {}, []
    for tc in tool_calls:
        name = tc["name"]
        if name == "think_tool":
            content = think_tool.invoke(tc["args"])
        elif name not in tools:
            content = f"Tool {name!r} is not permitted (read-only file tools only)."
            errors.append(RunError(stage="mcp", message=f"blocked tool call {name!r}").model_dump())
        else:
            try:
                raw = await asyncio.wait_for(tools[name].ainvoke(tc["args"]), timeout=MCP_TOOL_TIMEOUT_S)
                text = raw if isinstance(raw, str) else str(raw)
                path = str(tc["args"].get("path") or tc["args"].get("paths") or name)
                src = _file_source(path, text, b.max_source_chars)
                if name in {"read_file", "read_text_file", "read_multiple_files"}:
                    sources[src.id] = src.model_dump()
                content = f"[{src.id}] {path}\n" + wrap_untrusted(text, source_id=src.id, max_chars=b.max_source_chars)
            except Exception as exc:
                content = f"TOOL FAILED: {name}: {type(exc).__name__}"
                errors.append(RunError(stage="mcp", provider="mcp-filesystem", message=content).model_dump())
        messages.append(ToolMessage(content=content, name=name, tool_call_id=tc["id"]))
    return {"researcher_messages": messages, "sources": sources, "errors": errors}


def _mcp_prompt(state: ResearcherState) -> str:
    left = get_settings().budgets.max_researcher_loops - state.get("tool_call_iterations", 0)
    return (research_agent_prompt_with_mcp.format(date=get_today_str()) + "\n" + UNTRUSTED_POLICY
            + research_runtime_rules.format(search_allowance=left).replace("searches", "tool rounds"))


agent_mcp = build_researcher(tools=_mcp_tools, executor=mcp_tool_executor, system_prompt=_mcp_prompt)
