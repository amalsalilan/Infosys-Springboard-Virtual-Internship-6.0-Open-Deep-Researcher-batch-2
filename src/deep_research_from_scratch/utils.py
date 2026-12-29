"""Research utilities and tools shared by all graphs."""

from __future__ import annotations

import platform
import subprocess
from datetime import datetime
from pathlib import Path

from langchain_core.tools import tool


def get_today_str() -> str:
    """Get current date in a human-readable, platform-independent format."""
    now = datetime.now()
    return f"{now:%a %b} {now.day}, {now.year}"


def get_current_dir() -> Path:
    """Get the directory of this module (works in notebooks too)."""
    try:
        return Path(__file__).resolve().parent
    except NameError:  # pragma: no cover
        return Path.cwd()


def convert_path_for_mcp(path: Path) -> str:
    """Convert a WSL path to Windows format for Windows Node.js MCP servers."""
    path_str = str(path)
    if platform.system() == "Linux" and "microsoft" in platform.release().lower():
        try:
            result = subprocess.run(["wslpath", "-w", path_str], capture_output=True, text=True, check=True, timeout=5)
            return result.stdout.strip()
        except Exception:
            return path_str
    return path_str


@tool(parse_docstring=True)
def tavily_search(query: str) -> str:
    """Search the web for one focused query and return sources with ids.

    Results are executed by the graph's tool node (bounded, deduplicated and
    recorded in the source registry); calling this function directly is not
    supported.

    Args:
        query: A single, specific search query.
    """
    raise RuntimeError("tavily_search is executed by the research tool node.")


@tool(parse_docstring=True)
def think_tool(reflection: str) -> str:
    """Record a short reflection on findings, gaps and the next step.

    Use after each search: what was found (cite source ids), what is still
    missing, whether sources conflict, and whether to search again or stop.

    Args:
        reflection: Your reflection on research progress, gaps and next steps.
    """
    return f"Reflection recorded: {reflection}"
