"""Run the evaluation set and write metrics (see evals/README.md for definitions).

    uv run python evals/run_eval.py --mode offline        # deterministic, fixtures + fake models
    uv run python evals/run_eval.py --mode live --limit 2 # real providers (costs money, sends data)

Offline results test pipeline mechanics only. They are never research results.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def load(mode: str, limit: int | None) -> list[dict]:
    rows = [json.loads(line) for line in (ROOT / "dataset.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if r["mode"] == mode]
    return rows[:limit] if limit else rows


def metrics_for(item: dict, out: dict, seconds: float) -> dict:
    from deep_research_from_scratch.sources import duplicate_rate

    rep = out.get("report", {})
    val = rep.get("validation", {})
    sources = out.get("sources", {})
    domains = {s["publisher"] for s in sources.values()}
    expected = item.get("expected_domains", [])
    resolved, unresolved = len(val.get("resolved", [])), len(val.get("unresolved_markers", []))
    factual, uncited = val.get("factual_sentences", 0), val.get("uncited_sentences", 0)
    usage = out.get("usage", {})
    disagreements = re.search(r"## Disagreements and uncertainty\n+(.*?)(\n## |\Z)", out.get("final_report", ""), re.S)
    return {
        "id": item["id"],
        "citation_resolution_rate": None if resolved + unresolved == 0 else resolved / (resolved + unresolved),
        "citation_coverage": None if not factual or not sources else 1 - uncited / factual,
        "domain_recall": None if not expected else sum(any(d == e or d.endswith("." + e) for d in domains) for e in expected) / len(expected),
        "duplicate_rate": duplicate_rate(out.get("raw_result_urls", [])),
        "sources": len(sources),
        "evidence_items": len(out.get("evidence", [])),
        "search_calls": usage.get("search_calls", 0),
        "failed_search_calls": usage.get("failed_calls", 0),
        "model_calls": usage.get("model_calls", 0),
        "errors": [e["message"] for e in out.get("errors", [])][:10],
        "runtime_s": round(seconds, 2),
        "no_evidence_report": "# No evidence retrieved" in out.get("final_report", ""),
        "expect_no_evidence": item.get("expect_no_evidence", False),
        "failure_behaviour_ok": (("# No evidence retrieved" in out.get("final_report", "")) == item.get("expect_no_evidence", False)),
        "injection_flagged": any("possible_injection" in s["flags"] for s in sources.values()),
        "disagreements_section_nonempty": bool(disagreements and disagreements.group(1).strip() not in {"", "None identified."}),
        "is_test_fixture_output": rep.get("is_test_fixture_output", False),
    }


def write_annotation_sheet(path: Path, item: dict, out: dict) -> None:
    """One row per cited sentence with the cited excerpts, for manual support labelling."""
    rep = out.get("report", {})
    cites = {c["number"]: c for c in rep.get("citations", [])}
    body = out.get("final_report", "").split("## Sources")[0]
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["question_id", "sentence", "citations", "cited_titles", "cited_excerpts", "label(supported|partial|unsupported)", "notes"])
        for sent in re.split(r"(?<=[.!?])\s+", body):
            nums = [int(n) for n in re.findall(r"\[(\d+)\]", sent)]
            if nums:
                w.writerow([item["id"], sent.strip(), " ".join(map(str, nums)),
                            " | ".join(cites[n]["title"] for n in nums if n in cites),
                            " | ".join(cites[n]["excerpt"] for n in nums if n in cites), "", ""])


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["offline", "live"], default="offline")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out", default=str(ROOT / "results"))
    args = ap.parse_args()

    if args.mode == "offline":
        os.environ["ODR_SEARCH_PROVIDER"] = "fixtures"
        from deep_research_from_scratch.testing import install_fixture_models

        install_fixture_models()
    else:
        os.environ.setdefault("ODR_SEARCH_PROVIDER", "tavily")
        if os.environ["ODR_SEARCH_PROVIDER"] != "tavily":
            print("Live mode requires ODR_SEARCH_PROVIDER=tavily.", file=sys.stderr)
            return 2
        from dotenv import load_dotenv

        load_dotenv()
    from langchain_core.messages import HumanMessage

    from deep_research_from_scratch.providers.llm import validate_configuration
    from deep_research_from_scratch.research_agent_full import agent

    validate_configuration()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    sheet = out_dir / f"{args.mode}-{stamp}-annotations.csv"
    results = []
    for item in load(args.mode, args.limit):
        t0 = time.time()
        try:
            out = await agent.ainvoke({"messages": [HumanMessage(content=item["question"])]})
        except Exception as exc:  # record, keep going
            results.append({"id": item["id"], "crashed": f"{type(exc).__name__}: {exc}"})
            continue
        m = metrics_for(item, out, time.time() - t0)
        results.append(m)
        write_annotation_sheet(sheet, item, out)
        (out_dir / f"{args.mode}-{stamp}-{item['id']}.md").write_text(out.get("final_report", ""), encoding="utf-8")
        print(json.dumps(m))

    def mean(key):
        vals = [r[key] for r in results if isinstance(r.get(key), int | float) and not isinstance(r.get(key), bool)]
        return round(sum(vals) / len(vals), 3) if vals else None

    summary = {
        "mode": args.mode,
        "label": "TEST FIXTURES — pipeline mechanics only, not research quality" if args.mode == "offline" else "LIVE providers",
        "n": len(results),
        "crashes": sum("crashed" in r for r in results),
        **{f"mean_{k}": mean(k) for k in ["citation_resolution_rate", "citation_coverage", "domain_recall", "duplicate_rate",
                                         "search_calls", "model_calls", "runtime_s"]},
        "failure_behaviour_ok": sum(bool(r.get("failure_behaviour_ok")) for r in results),
        "annotation_sheet": str(sheet),
        "items": results,
    }
    path = out_dir / f"{args.mode}-{stamp}.json"
    path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSummary written to {path}")
    print(json.dumps({k: v for k, v in summary.items() if k != "items"}, indent=2))
    return 0 if summary["crashes"] == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
