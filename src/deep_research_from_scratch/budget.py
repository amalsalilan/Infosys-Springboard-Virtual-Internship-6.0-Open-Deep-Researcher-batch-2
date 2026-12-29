"""Run budget accounting stored in graph state (so it survives checkpoints)."""

from __future__ import annotations

import time
from typing import Any

#: Counters accumulated across a run: search_calls, model_calls, failed_calls,
#: started_at (epoch seconds). A delta containing ``reset: True`` starts over.
Usage = dict[str, Any]


def merge_usage(left: Usage | None, right: Usage | None) -> Usage:
    """LangGraph reducer: sum counters; a new ``started_at`` (new run) replaces the old one."""
    delta = dict(right or {})
    if delta.pop("reset", False):  # a new run on the same thread starts from zero
        return delta
    out = dict(left or {})
    for k, v in delta.items():
        out[k] = v if k == "started_at" else out.get(k, 0) + v
    return out


def remaining_searches(usage: Usage | None, max_search_calls: int) -> int:
    """Return searches still allowed this run."""
    return max(0, max_search_calls - int((usage or {}).get("search_calls", 0)))


def time_exhausted(usage: Usage | None, max_run_seconds: int) -> bool:
    """Return True when the run has exceeded its wall-clock budget."""
    start = (usage or {}).get("started_at")
    return bool(start and max_run_seconds and time.time() - start > max_run_seconds)
