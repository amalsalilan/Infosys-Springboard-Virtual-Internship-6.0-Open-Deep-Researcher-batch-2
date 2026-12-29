from __future__ import annotations

from datetime import UTC, date, datetime

from .config import settings


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def evaluation_date() -> date:
    if settings.evaluation_date:
        return date.fromisoformat(settings.evaluation_date)
    return datetime.now(UTC).date()
