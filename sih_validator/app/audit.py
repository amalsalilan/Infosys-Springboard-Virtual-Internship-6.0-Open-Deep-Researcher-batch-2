"""Append-oriented audit trail with a SHA-256 hash chain.

The chain makes in-place edits of individual rows *detectable* via verify_chain(). It is not
tamper-proof: anyone with write access to the database file can rebuild the whole chain.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3

from .timeutil import now

GENESIS = "0" * 64


def _digest(prev: str, ts, actor, role, action, case_id, finding_id, ruleset, details_json) -> str:
    payload = json.dumps([prev, ts, actor, role, action, case_id, finding_id, ruleset, details_json],
                         separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def record(conn: sqlite3.Connection, actor: str, role: str, action: str, case_id: str | None = None,
           finding_id: str | None = None, ruleset: str | None = None, **details) -> None:
    last = conn.execute("SELECT hash FROM audit_events ORDER BY seq DESC LIMIT 1").fetchone()
    prev = last["hash"] if last else GENESIS
    ts = now()
    dj = json.dumps(details, sort_keys=True, default=str)
    h = _digest(prev, ts, actor, role, action, case_id, finding_id, ruleset, dj)
    conn.execute(
        "INSERT INTO audit_events(ts,actor,role,action,case_id,finding_id,ruleset,details_json,prev_hash,hash)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (ts, actor, role, action, case_id, finding_id, ruleset, dj, prev, h),
    )


def verify_chain(conn: sqlite3.Connection) -> dict:
    prev = GENESIS
    n = 0
    for r in conn.execute("SELECT * FROM audit_events ORDER BY seq"):
        n += 1
        expect = _digest(prev, r["ts"], r["actor"], r["role"], r["action"], r["case_id"], r["finding_id"],
                         r["ruleset"], r["details_json"])
        if r["prev_hash"] != prev or r["hash"] != expect:
            return {"ok": False, "events": n, "broken_at_seq": r["seq"]}
        prev = r["hash"]
    return {"ok": True, "events": n, "head": prev}
