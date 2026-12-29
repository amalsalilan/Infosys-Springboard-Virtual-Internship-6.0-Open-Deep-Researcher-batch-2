"""SQLite persistence (local file under data/, outside the static web root)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  id TEXT PRIMARY KEY, category TEXT NOT NULL, ruleset_id TEXT NOT NULL, ruleset_version TEXT NOT NULL,
  institution_label TEXT NOT NULL, form_json TEXT NOT NULL, submitted_at TEXT, status TEXT NOT NULL,
  reviewer TEXT, synthetic INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, last_run_id TEXT
);
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id), doc_type TEXT NOT NULL,
  original_name TEXT NOT NULL, stored_name TEXT NOT NULL, sha256 TEXT NOT NULL, size INTEGER NOT NULL,
  media_type TEXT NOT NULL, pages INTEGER, width INTEGER, height INTEGER,
  processing_status TEXT NOT NULL, processing_reason TEXT, signals_json TEXT NOT NULL DEFAULT '[]',
  uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_doc_hash ON documents(sha256);
CREATE TABLE IF NOT EXISTS extracted_fields (
  id INTEGER PRIMARY KEY AUTOINCREMENT, document_id TEXT NOT NULL REFERENCES documents(id),
  field TEXT NOT NULL, ocr_value TEXT, value TEXT, confidence REAL, page INTEGER, excerpt TEXT,
  bbox_json TEXT, provider TEXT NOT NULL, corrected_by TEXT, corrected_at TEXT, correction_reason TEXT
);
CREATE TABLE IF NOT EXISTS findings (
  id TEXT PRIMARY KEY, case_id TEXT NOT NULL, run_id TEXT NOT NULL, kind TEXT NOT NULL,
  rule_id TEXT NOT NULL, rule_version TEXT NOT NULL, ruleset_version TEXT NOT NULL,
  outcome TEXT NOT NULL, severity TEXT NOT NULL, reason TEXT NOT NULL, target TEXT,
  evidence_json TEXT NOT NULL, next_step TEXT NOT NULL, review_status TEXT NOT NULL,
  review_reason TEXT, reviewed_by TEXT, reviewed_at TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS verifications (
  id TEXT PRIMARY KEY, case_id TEXT NOT NULL, document_id TEXT, provider TEXT NOT NULL,
  authority TEXT NOT NULL, reference_id TEXT, status TEXT NOT NULL, detail TEXT,
  requested_at TEXT NOT NULL, responded_at TEXT, synthetic INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL, role TEXT NOT NULL,
  action TEXT NOT NULL, case_id TEXT, finding_id TEXT, ruleset TEXT, details_json TEXT NOT NULL,
  prev_hash TEXT NOT NULL, hash TEXT NOT NULL
);
-- Append-oriented: the application never updates or deletes audit rows, and these triggers refuse it.
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
"""


def connect() -> sqlite3.Connection:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def tx():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    with tx() as c:
        c.executescript(SCHEMA)


def row(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in list(d):
        if k.endswith("_json") and d[k] is not None:
            d[k[:-5]] = json.loads(d.pop(k))
    return d


def rows(rs) -> list[dict]:
    return [row(r) for r in rs]
