from __future__ import annotations

import re
from datetime import date, datetime


def norm_name(s: str | None) -> str:
    if not s:
        return ""

    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def parse_date(s: str | None) -> date | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(s.strip(), fmt).date()
        except ValueError:
            continue
    return None
