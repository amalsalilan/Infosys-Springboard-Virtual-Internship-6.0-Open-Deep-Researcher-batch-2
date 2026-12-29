"""Measure prototype behaviour on the labelled SYNTHETIC seed cases. Results say nothing about real-world performance.

Usage: uv run python -m scripts.evaluate   (uses a temporary data dir; does not touch data/)
"""

from __future__ import annotations

import json
import tempfile
import time
from datetime import date
from pathlib import Path

from app import db, rules, seed, service
from app.config import settings
from app.verification import MockIssuerProvider


def main() -> None:
    labels = json.loads((settings.mock_dir / "labels.json").read_text())
    settings.data_dir = Path(tempfile.mkdtemp()) / "data"
    settings.evaluation_date = "2026-12-29"
    rules.load_all.cache_clear()
    t0 = time.perf_counter()
    seed.reset_and_seed()
    seed_s = time.perf_counter() - t0
    with db.tx() as c:
        ndocs = c.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        # field extraction accuracy (exact match after strip)
        tot = ok = 0
        for d in c.execute("SELECT id, original_name FROM documents"):
            exp = labels["expected_fields"].get(d["original_name"])
            if not exp:
                continue
            q = "SELECT field, ocr_value FROM extracted_fields WHERE document_id=?"
            got = {r["field"]: r["ocr_value"] for r in c.execute(q, (d["id"],))}
            for k, v in exp.items():
                tot += 1
                ok += (got.get(k) or "").strip() == v
        # flag precision/recall at the (case, rule_id) level
        tp = fp = fn = 0
        per_case = {}
        for cid, exp in labels["expected_flags"].items():
            case = service._case(c, cid)
            got = {f["rule_id"] for f in service.case_findings(c, case) if f["outcome"] != "pass"}
            exp = set(exp)
            tp += len(got & exp)
            fp += len(got - exp)
            fn += len(exp - got)
            per_case[cid] = {"missed": sorted(exp - got), "unexpected": sorted(got - exp)}
        # timing per check run
        t1 = time.perf_counter()
        for cid in labels["expected_flags"]:
            service.run_checks(c, seed.REVIEWER, cid)
        run_ms = (time.perf_counter() - t1) / len(labels["expected_flags"]) * 1000
    reg = json.loads((settings.mock_dir / "issuer_registry.json").read_text())
    unavailable = MockIssuerProvider(reg).verify("SYN-POLLUTION-BOARD", "PCB-SYN-5005", "x", date(2026, 12, 29))
    out = {
        "dataset": f"5 synthetic seed cases, {ndocs} synthetic documents (labelled by hand) - NOT real-world data",
        "documents_processed": ndocs,
        "field_extraction_exact_match": f"{ok}/{tot} = {ok / tot:.1%}",
        "flag_precision": f"{tp}/{tp + fp} = {tp / (tp + fp):.1%}",
        "flag_recall": f"{tp}/{tp + fn} = {tp / (tp + fn):.1%}",
        "per_case_errors": per_case,
        "seed_and_process_all_seconds": round(seed_s, 2),
        "avg_run_checks_ms": round(run_ms, 1),
        "provider_unavailable_behaviour": unavailable.status,
    }
    print(json.dumps(out, indent=2))  # noqa: T201


if __name__ == "__main__":
    main()
