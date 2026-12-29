"""Deterministic rule evaluation and anomaly indicators.

Compliance findings (rule outcomes) are kept separate from anomaly indicators. Anomaly indicators are
prompts for investigation, never proof of forgery or misconduct. There is no aggregate risk score.
"""

from __future__ import annotations

import re
from datetime import date

from .config import settings
from .normalize import norm_name, parse_date

NEXT = {
    "missing": "Request the missing document from the applicant (Request additional evidence).",
    "low_conf": "Open the document, confirm the value and correct the extracted field if needed.",
    "format": "Check the source document; correct the extraction or request a corrected document.",
    "expired": "Request a currently valid document or evidence of renewal.",
    "mismatch": "Compare the cited excerpts; request clarification or escalate for manual review.",
    "unreadable": "Open the file manually or request a readable copy.",
    "image": "Request clearer photographs or consider recommending a physical inspection.",
    "pass": "No action needed; reviewer may confirm.",
}


def _ev(doc: dict, field: dict | None = None) -> dict:
    e = {"document_id": doc["id"], "doc_type": doc["doc_type"], "file": doc["original_name"],
         "sha256": doc["sha256"][:12]}
    if field:
        e.update({"field": field["field"], "value": field["value"], "page": field["page"],
                  "excerpt": field["excerpt"], "bbox": field.get("bbox"), "confidence": field["confidence"]})
    return e


def _f(kind, rule, outcome, severity, reason, target, evidence, next_key):
    return {"kind": kind, "rule_id": rule["id"], "rule_version": rule["version"], "outcome": outcome,
            "severity": severity, "reason": reason, "target": target, "evidence": evidence,
            "next_step": NEXT[next_key]}


def evaluate(case: dict, rules: list[dict], docs: list[dict], on: date) -> list[dict]:
    form = case["form"]
    out: list[dict] = []
    for rule in rules:
        before = len(out)
        passed_ev: list[dict] = []
        checks = {c["type"]: c for c in rule["checks"]}
        mine = [d for d in docs if d["doc_type"] in rule["accepted_doc_types"]]
        usable = [d for d in mine if d["processing_status"] == "accepted"]
        low_seen: set = set()

        if "document_present" in checks:
            if not mine:
                if rule["required"]:
                    out.append(_f("compliance", rule, "fail", "high",
                                  f"Required document ({', '.join(rule['accepted_doc_types'])}) was not submitted.",
                                  rule["accepted_doc_types"][0], [], "missing"))
                continue
            if not usable:
                out.append(_f("compliance", rule, "needs_review", "high",
                              "Document was submitted but could not be processed automatically: "
                              + "; ".join(d["processing_reason"] or "unreadable" for d in mine),
                              mine[0]["doc_type"], [_ev(d) for d in mine], "unreadable"))
                continue

        for d in usable:
            fields = {f["field"]: f for f in d["fields"]}
            for c in rule["checks"]:
                t = c["type"]
                if t == "image_quality":
                    if (d["width"] or 0) < c["min_width"] or (d["height"] or 0) < c["min_height"]:
                        out.append(_f("compliance", rule, "needs_review", "low",
                                      f"Image is {d['width']}x{d['height']}px, below the configured "
                                      f"{c['min_width']}x{c['min_height']} legibility threshold. The image alone "
                                      "cannot establish infrastructure compliance.", d["doc_type"], [_ev(d)], "image"))
                    else:
                        passed_ev.append(_ev(d))
                    continue
                if "field" not in c or t == "match_across":
                    continue
                fld = fields.get(c["field"])
                tgt = f"{d['doc_type']}.{c['field']}"
                if not fld or fld["value"] is None:
                    if t == "field_required" or t in ("not_expired",):
                        out.append(_f("compliance", rule, "fail" if t == "field_required" else "needs_review",
                                      "medium", f"Field '{c['field']}' was not found in the document.", tgt,
                                      [_ev(d)], "missing" if t == "field_required" else "unreadable"))
                    continue
                if fld["confidence"] is not None and fld["confidence"] < settings.low_confidence \
                        and not fld.get("corrected_by"):
                    key = (d["id"], c["field"])
                    if key not in low_seen:
                        low_seen.add(key)
                        out.append(_f("compliance", rule, "needs_review", "medium",
                                      f"Field '{c['field']}' extracted with low confidence ({fld['confidence']:.2f} "
                                      f"< {settings.low_confidence}); automated check not applied.", tgt,
                                      [_ev(d, fld)], "low_conf"))
                    continue
                val = fld["value"]
                if t == "field_required":
                    passed_ev.append(_ev(d, fld))
                elif t == "format":
                    if not re.fullmatch(c["pattern"], val):
                        out.append(_f("compliance", rule, "fail", "medium",
                                      f"'{val}' does not match the configured format ({c.get('hint', c['pattern'])}).",
                                      tgt, [_ev(d, fld)], "format"))
                elif t == "not_expired":
                    dt = parse_date(val)
                    if not dt:
                        out.append(_f("compliance", rule, "needs_review", "medium",
                                      f"Date '{val}' could not be parsed.", tgt, [_ev(d, fld)], "format"))
                    elif dt < on:
                        out.append(_f("compliance", rule, "fail", "high",
                                      f"Document validity ended {dt.isoformat()}, before evaluation date {on}.",
                                      tgt, [_ev(d, fld)], "expired"))
                    else:
                        passed_ev.append(_ev(d, fld))
                elif t == "match_form":
                    fv = form.get(c["form_field"])
                    if norm_name(fv) != norm_name(val):
                        out.append(_f("compliance", rule, "fail", "high",
                                      f"Document value '{val}' differs from application form "
                                      f"{c['form_field']} '{fv}'.", tgt,
                                      [_ev(d, fld), {"source": "application_form", "field": c["form_field"],
                                                     "value": fv}], "mismatch"))

        if "match_across" in checks:
            fname = checks["match_across"]["field"]
            seen: dict[str, list[dict]] = {}
            for d in docs:
                if d["processing_status"] != "accepted":
                    continue
                for f in d["fields"]:
                    if f["field"] == fname and f["value"]:
                        seen.setdefault(norm_name(f["value"]), []).append(_ev(d, f))
            if len(seen) > 1:
                ev = [e for group in seen.values() for e in group]
                out.append(_f("compliance", rule, "fail", "high",
                              f"'{fname}' has {len(seen)} different values across documents: "
                              + " | ".join(sorted({e['value'] for e in ev})), fname, ev, "mismatch"))
            else:
                passed_ev = [e for g in seen.values() for e in g]

        if len(out) == before:
            out.append(_f("compliance", rule, "pass", "info", f"All configured checks passed: {rule['description']}",
                          ",".join(rule["accepted_doc_types"]) or "case", passed_ev[:6], "pass"))
    return out


ANOMALY_RULES = {
    "ANOM-DUP-HASH": "1.0.0",
    "ANOM-DUP-REF": "1.0.0",
    "ANOM-PDF_ACTIVE_CONTENT": "1.0.0",
    "ANOM-PDF_EDITOR_METADATA": "1.0.0",
    "ANOM-IMG_NO_CAPTURE_TIME": "1.0.0",
    "SYS-INTAKE": "1.0.0",
}


def anomaly(code: str, severity: str, reason: str, target: str, evidence: list[dict], next_step: str) -> dict:
    return {"kind": "anomaly", "rule_id": code, "rule_version": ANOMALY_RULES[code], "outcome": "indicator",
            "severity": severity, "reason": reason + " (Indicator for investigation only - not proof of forgery, "
            "fraud or misconduct.)", "target": target, "evidence": evidence, "next_step": next_step}
