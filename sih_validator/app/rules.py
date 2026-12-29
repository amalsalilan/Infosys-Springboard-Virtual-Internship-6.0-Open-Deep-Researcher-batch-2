"""Versioned, configurable checklist rules loaded from rules/*.json."""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache

from .config import settings


def _vkey(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


@lru_cache(maxsize=1)
def load_all() -> dict[str, dict]:
    out = {}
    for p in sorted(settings.rules_dir.glob("*.json")):
        rs = json.loads(p.read_text(encoding="utf-8"))
        for key in ("ruleset_id", "version", "effective_from", "source", "categories", "document_types"):
            if key not in rs:
                raise ValueError(f"{p.name}: missing '{key}'")
        out[rs["version"]] = rs
    return out


def get(version: str) -> dict:
    try:
        return load_all()[version]
    except KeyError:
        raise KeyError(f"Unknown ruleset version {version}") from None


def select(category: str, on: date, version: str | None = None) -> dict:
    """Pick an explicit version, else the newest version effective on `on` that defines the category."""
    if version:
        rs = get(version)
        if category not in rs["categories"]:
            raise KeyError(f"Category {category} not in ruleset {version}")
        return rs
    candidates = [rs for rs in load_all().values()
                  if date.fromisoformat(rs["effective_from"]) <= on and category in rs["categories"]]
    if not candidates:
        raise KeyError(f"No ruleset effective on {on} for {category}")
    return max(candidates, key=lambda rs: _vkey(rs["version"]))


def rules_for(rs: dict, category: str) -> list[dict]:
    return rs["categories"][category]["rules"]


def categories() -> dict[str, str]:
    out = {}
    for rs in load_all().values():
        for k, v in rs["categories"].items():
            out[k] = v["label"]
    return out
