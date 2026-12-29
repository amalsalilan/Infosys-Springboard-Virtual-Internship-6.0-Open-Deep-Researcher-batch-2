"""Case workflow: intake, processing, checks, verification, reviewer actions. All writes are audited."""

from __future__ import annotations

import json
import sqlite3
import uuid

from fastapi import HTTPException

from . import audit, documents, ocr, rules, validation, verification
from .auth import User, require
from .timeutil import evaluation_date, now

REVIEW_ACTIONS = {"resolve", "request_evidence", "escalate", "acknowledge"}
OPEN_REVIEW = "open"


def _case(conn, case_id: str) -> dict:
    r = conn.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Case not found")
    d = dict(r)
    d["form"] = json.loads(d.pop("form_json"))
    return d


def create_case(conn, user: User, category: str, institution_label: str, form: dict,
                version: str | None = None, case_id: str | None = None, submitted_at: str | None = None) -> str:
    require(user, "create_case")
    if category not in rules.categories():
        raise HTTPException(400, f"Unknown category {category}")
    try:
        rs = rules.select(category, evaluation_date(), version)
    except KeyError as e:
        raise HTTPException(400, str(e)) from None
    label = institution_label.strip()[:120]
    if "synthetic" not in label.lower():
        label = f"{label} [SYNTHETIC]"
    form = {k: str(v)[:200] for k, v in form.items() if k in ("institution_name", "trust_reg_no", "district",
                                                              "proposed_intake", "contact_label")}
    cid = case_id or f"CASE-SYN-{uuid.uuid4().hex[:6].upper()}"
    conn.execute("INSERT INTO cases(id,category,ruleset_id,ruleset_version,institution_label,form_json,"
                 "submitted_at,status,reviewer,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (cid, category, rs["ruleset_id"], rs["version"], label, json.dumps(form),
                  submitted_at or now()[:10], "submitted", None, now()))
    audit.record(conn, user.name, user.role, "case_created", cid, ruleset=f"{rs['ruleset_id']}@{rs['version']}",
                 category=category, ruleset_source=rs["source"][:80])
    return cid


def upload_document(conn, user: User, case_id: str, doc_type: str, filename: str, declared: str | None,
                    data: bytes) -> dict:
    require(user, "upload")
    case = _case(conn, case_id)
    rs = rules.get(case["ruleset_version"])
    dt = rs["document_types"].get(doc_type)
    if not dt:
        raise HTTPException(400, f"Unknown document type {doc_type}")
    name = documents.safe_display_name(filename)
    try:
        res = documents.inspect(data, name, declared, dt["accepted_formats"])
    except documents.IntakeRejected as e:
        audit.record(conn, user.name, user.role, "upload_rejected", case_id, doc_type=doc_type, file=name,
                     reason=str(e))
        conn.commit()
        raise HTTPException(415, str(e)) from None
    documents.store(data, res.stored_name)
    did = f"DOC-{uuid.uuid4().hex[:8].upper()}"
    conn.execute("INSERT INTO documents(id,case_id,doc_type,original_name,stored_name,sha256,size,media_type,pages,"
                 "width,height,processing_status,processing_reason,signals_json,uploaded_by,uploaded_at)"
                 " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (did, case_id, doc_type, name, res.stored_name, res.sha256, res.size, res.kind, res.pages,
                  res.width, res.height, res.status, res.reason, json.dumps(res.signals), user.name, now()))
    audit.record(conn, user.name, user.role, "document_uploaded", case_id, doc_type=doc_type, document_id=did,
                 sha256=res.sha256, size=res.size, intake_status=res.status, intake_reason=res.reason)
    if res.status == "accepted" and dt["fields"]:
        _extract(conn, user, case_id, did, data, res.kind, dt["fields"])
    return {"document_id": did, "status": _doc_status(conn, did), "sha256": res.sha256}


def _doc_status(conn, did):
    r = conn.execute("SELECT processing_status, processing_reason FROM documents WHERE id=?", (did,)).fetchone()
    return {"processing_status": r[0], "processing_reason": r[1]}


def _extract(conn, user, case_id, did, data, kind, specs, providers=None):
    try:
        tr = ocr.extract_text(data, kind, providers)
    except Exception as exc:
        tr = None
        reason = f"Text extraction failed ({type(exc).__name__}); routed to manual review"
    else:
        reason = "No OCR provider available for this format (install tesseract to enable image OCR)" \
            if tr is None else (tr.note if not tr.segments else None)
    if tr is None or not tr.segments:
        conn.execute("UPDATE documents SET processing_status='manual_review', processing_reason=? WHERE id=?",
                     (reason, did))
        audit.record(conn, user.name, user.role, "extraction_unavailable", case_id, document_id=did, reason=reason)
        return
    cands = ocr.extract_fields(tr, specs)
    for c in cands:
        conn.execute("INSERT INTO extracted_fields(document_id,field,ocr_value,value,confidence,page,excerpt,"
                     "bbox_json,provider) VALUES (?,?,?,?,?,?,?,?,?)",
                     (did, c.field, c.value, c.value, c.confidence, c.page, c.excerpt,
                      json.dumps(c.bbox) if c.bbox else None, tr.provider))
    audit.record(conn, user.name, user.role, "fields_extracted", case_id, document_id=did, provider=tr.provider,
                 fields={c.field: c.confidence for c in cands})


def documents_with_fields(conn, case_id: str) -> list[dict]:
    docs = []
    for d in conn.execute("SELECT * FROM documents WHERE case_id=? ORDER BY uploaded_at, id", (case_id,)):
        d = dict(d)
        d["signals"] = json.loads(d.pop("signals_json"))
        d.pop("stored_name")
        d["fields"] = []
        for f in conn.execute("SELECT * FROM extracted_fields WHERE document_id=? ORDER BY id", (d["id"],)):
            f = dict(f)
            f["bbox"] = json.loads(f.pop("bbox_json")) if f["bbox_json"] else None
            d["fields"].append(f)
        docs.append(d)
    return docs


def correct_field(conn, user: User, field_id: int, value: str, reason: str) -> None:
    require(user, "correct_field")
    if not reason or len(reason.strip()) < 5:
        raise HTTPException(400, "A correction reason (min 5 chars) is required")
    f = conn.execute("SELECT f.*, d.case_id FROM extracted_fields f JOIN documents d ON d.id=f.document_id"
                     " WHERE f.id=?", (field_id,)).fetchone()
    if not f:
        raise HTTPException(404, "Field not found")
    conn.execute("UPDATE extracted_fields SET value=?, corrected_by=?, corrected_at=?, correction_reason=?"
                 " WHERE id=?", (value[:200], user.name, now(), reason[:500], field_id))
    audit.record(conn, user.name, user.role, "field_corrected", f["case_id"], document_id=f["document_id"],
                 field=f["field"], ocr_value=f["ocr_value"], previous_value=f["value"], new_value=value[:200],
                 reason=reason[:500])


def _anomalies(conn, case_id: str, docs: list[dict]) -> list[dict]:
    out = []
    for d in docs:
        dups = conn.execute("SELECT id, case_id, doc_type FROM documents WHERE sha256=? AND id<>?",
                            (d["sha256"], d["id"])).fetchall()
        if dups:
            where = ", ".join(f"{r['id']} ({r['doc_type']}) in {r['case_id']}" for r in dups)
            out.append(validation.anomaly("ANOM-DUP-HASH", "medium",
                                          f"Byte-identical file (SHA-256 {d['sha256'][:12]}...) also submitted as {where}.",
                                          d["doc_type"], [validation._ev(d)] + [{"document_id": r["id"],
                                                                                 "case_id": r["case_id"]} for r in dups],
                                          "Compare both submissions; confirm with the applicant whether reuse is "
                                          "legitimate."))
        for s in d["signals"]:
            code = f"ANOM-{s['code']}"
            sev = "low" if s["code"] == "IMG_NO_CAPTURE_TIME" else "medium"
            out.append(validation.anomaly(code, sev, s["detail"], d["doc_type"], [validation._ev(d)],
                                          "Inspect the file manually; request the original from the issuer if needed."))
        if d["processing_status"] != "accepted":
            out.append({"kind": "processing", "rule_id": "SYS-INTAKE", "rule_version": "1.0.0",
                        "outcome": "needs_review", "severity": "high",
                        "reason": f"{d['original_name']}: {d['processing_reason']}", "target": d["doc_type"],
                        "evidence": [validation._ev(d)], "next_step": validation.NEXT["unreadable"]})
        for f in d["fields"]:
            if f["field"] in ("certificate_no", "reg_no", "document_no", "approval_no", "consent_no") and f["value"]:
                other = conn.execute(
                    "SELECT d.case_id, d.id FROM extracted_fields f JOIN documents d ON d.id=f.document_id "
                    "WHERE f.field=? AND f.value=? AND d.case_id<>? AND d.sha256<>?",
                    (f["field"], f["value"], case_id, d["sha256"])).fetchall()
                if other:
                    out.append(validation.anomaly(
                        "ANOM-DUP-REF", "medium",
                        f"Reference {f['value']} ({f['field']}) also appears in a different file in "
                        + ", ".join(sorted({o['case_id'] for o in other})) + ".",
                        f"{d['doc_type']}.{f['field']}", [validation._ev(d, f)],
                        "Verify the reference with the issuing authority."))
    return out


VER_OUTCOME = {"verified": ("pass", "info"), "mismatch": ("fail", "high"), "expired": ("fail", "high"),
               "pending": ("needs_review", "medium"), "source_unavailable": ("needs_review", "medium"),
               "manual_review_required": ("needs_review", "medium")}


def _verification_findings(conn, case_id: str) -> list[dict]:
    out = []
    latest = conn.execute(
        "SELECT v.* FROM verifications v WHERE case_id=? AND requested_at = (SELECT MAX(requested_at) FROM "
        "verifications v2 WHERE v2.case_id=v.case_id AND v2.document_id IS v.document_id) ORDER BY document_id",
        (case_id,)).fetchall()
    for v in latest:
        o, sev = VER_OUTCOME[v["status"]]
        out.append({"kind": "verification", "rule_id": "VER-ISSUER", "rule_version": "1.0.0", "outcome": o,
                    "severity": sev, "reason": f"{v['authority']}: {v['status']} - {v['detail']}",
                    "target": v["document_id"],
                    "evidence": [{"verification_id": v["id"], "provider": v["provider"], "reference_id":
                                  v["reference_id"], "requested_at": v["requested_at"],
                                  "responded_at": v["responded_at"], "synthetic": bool(v["synthetic"])}],
                    "next_step": "No action needed." if o == "pass" else
                    "Follow up with the issuing authority through an authorized channel; re-run verification later."})
    return out


def run_checks(conn, user: User, case_id: str) -> str:
    require(user, "run_checks")
    case = _case(conn, case_id)
    rs = rules.get(case["ruleset_version"])
    docs = documents_with_fields(conn, case_id)
    on = evaluation_date()
    found = validation.evaluate(case, rules.rules_for(rs, case["category"]), docs, on)
    found += _anomalies(conn, case_id, docs) + _verification_findings(conn, case_id)
    prev = {}
    if case["last_run_id"]:
        for p in conn.execute("SELECT * FROM findings WHERE run_id=? AND review_status NOT IN ('open','n/a')",
                              (case["last_run_id"],)):
            prev[(p["kind"], p["rule_id"], p["target"], p["outcome"], p["reason"])] = p
    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
    ts = now()
    for i, f in enumerate(found, 1):
        p = prev.get((f["kind"], f["rule_id"], f["target"], f["outcome"], f["reason"]))
        rstat = "n/a" if f["outcome"] == "pass" else (p["review_status"] if p else OPEN_REVIEW)
        conn.execute("INSERT INTO findings(id,case_id,run_id,kind,rule_id,rule_version,ruleset_version,outcome,"
                     "severity,reason,target,evidence_json,next_step,review_status,review_reason,reviewed_by,"
                     "reviewed_at,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (f"{run_id}-F{i:02d}", case_id, run_id, f["kind"], f["rule_id"], f["rule_version"],
                      rs["version"], f["outcome"], f["severity"], f["reason"], f["target"],
                      json.dumps(f["evidence"]), f["next_step"], rstat, p["review_reason"] if p else None,
                      p["reviewed_by"] if p else None, p["reviewed_at"] if p else None, ts))
    status = case["status"]
    if status in ("submitted", "draft"):
        status = "under_review"
    conn.execute("UPDATE cases SET last_run_id=?, status=? WHERE id=?", (run_id, status, case_id))
    counts = {}
    for f in found:
        counts[f"{f['kind']}:{f['outcome']}"] = counts.get(f"{f['kind']}:{f['outcome']}", 0) + 1
    audit.record(conn, user.name, user.role, "checks_run", case_id, ruleset=f"{rs['ruleset_id']}@{rs['version']}",
                 run_id=run_id, evaluation_date=on.isoformat(), counts=counts,
                 rules=[r["id"] + "@" + r["version"] for r in rules.rules_for(rs, case["category"])])
    return run_id


def run_verification(conn, user: User, case_id: str) -> list[dict]:
    require(user, "verify")
    case = _case(conn, case_id)
    rs = rules.get(case["ruleset_version"])
    provider = verification.get_provider()
    on = evaluation_date()
    results = []
    for d in documents_with_fields(conn, case_id):
        cfg = rs["document_types"].get(d["doc_type"], {}).get("verification")
        if not cfg:
            continue
        fields = {f["field"]: f["value"] for f in d["fields"]}
        req = now()
        r = provider.verify(cfg["authority"], fields.get(cfg["ref_field"]), fields.get(cfg["name_field"]), on)
        vid = f"VER-{uuid.uuid4().hex[:8].upper()}"
        conn.execute("INSERT INTO verifications(id,case_id,document_id,provider,authority,reference_id,status,"
                     "detail,requested_at,responded_at,synthetic) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (vid, case_id, d["id"], r.provider, r.authority, r.reference_id, r.status, r.detail, req,
                      None if r.status in ("pending", "source_unavailable") else now(), int(r.synthetic)))
        audit.record(conn, user.name, user.role, "verification_requested", case_id, document_id=d["id"],
                     verification_id=vid, provider=r.provider, authority=r.authority, reference_id=r.reference_id,
                     status=r.status, synthetic=r.synthetic)
        results.append({"id": vid, "document_id": d["id"], "status": r.status, "authority": r.authority})
    run_checks(conn, user, case_id)
    return results


def review_finding(conn, user: User, finding_id: str, action: str, reason: str) -> None:
    require(user, "review")
    if action not in REVIEW_ACTIONS:
        raise HTTPException(400, f"action must be one of {sorted(REVIEW_ACTIONS)}")
    if not reason or len(reason.strip()) < 5:
        raise HTTPException(400, "A reason (min 5 chars) is required for every reviewer action")
    f = conn.execute("SELECT * FROM findings WHERE id=?", (finding_id,)).fetchone()
    if not f:
        raise HTTPException(404, "Finding not found")
    case = _case(conn, f["case_id"])
    if f["run_id"] != case["last_run_id"]:
        raise HTTPException(409, "Finding belongs to a superseded run; act on the latest results")
    if action == "resolve" and f["severity"] in ("high", "critical") and f["outcome"] == "fail":
        require(user, "resolve_critical")
    new = {"resolve": "resolved", "request_evidence": "evidence_requested", "escalate": "escalated",
           "acknowledge": "acknowledged"}[action]
    conn.execute("UPDATE findings SET review_status=?, review_reason=?, reviewed_by=?, reviewed_at=? WHERE id=?",
                 (new, reason[:1000], user.name, now(), finding_id))
    case_status = {"request_evidence": "evidence_requested", "escalate": "escalated_manual_review"}.get(action)
    if case_status:
        conn.execute("UPDATE cases SET status=? WHERE id=?", (case_status, f["case_id"]))
    audit.record(conn, user.name, user.role, f"finding_{new}", f["case_id"], finding_id,
                 ruleset=f"DEMO-ILLUSTRATIVE@{f['ruleset_version']}", rule_id=f["rule_id"],
                 rule_version=f["rule_version"], previous_status=f["review_status"], reason=reason[:1000])


def record_review(conn, user: User, case_id: str, outcome: str, note: str) -> None:
    """Record a preliminary review. There is deliberately no 'approve/reject' - that is AICTE's decision."""
    require(user, "review")
    allowed = {"preliminary_review_complete": "preliminary_review_recorded",
               "request_additional_evidence": "evidence_requested",
               "escalate_for_manual_review": "escalated_manual_review",
               "recommend_inspection": "inspection_recommended"}
    if outcome not in allowed:
        raise HTTPException(400, f"outcome must be one of {sorted(allowed)}")
    if not note or len(note.strip()) < 5:
        raise HTTPException(400, "A review note is required")
    case = _case(conn, case_id)
    open_n = conn.execute("SELECT COUNT(*) FROM findings WHERE run_id=? AND review_status='open'",
                          (case["last_run_id"] or "",)).fetchone()[0]
    if outcome == "preliminary_review_complete" and (open_n or not case["last_run_id"]):
        raise HTTPException(409, f"{open_n} findings are still open (or checks not run); address them first")
    conn.execute("UPDATE cases SET status=?, reviewer=? WHERE id=?", (allowed[outcome], user.name, case_id))
    audit.record(conn, user.name, user.role, "review_recorded", case_id,
                 ruleset=f"{case['ruleset_id']}@{case['ruleset_version']}", outcome=outcome, note=note[:1000],
                 open_findings=open_n)


def assign(conn, user: User, case_id: str, reviewer: str) -> None:
    require(user, "assign")
    _case(conn, case_id)
    conn.execute("UPDATE cases SET reviewer=? WHERE id=?", (reviewer[:60], case_id))
    audit.record(conn, user.name, user.role, "case_assigned", case_id, reviewer=reviewer[:60])


def case_findings(conn, case: dict) -> list[dict]:
    out = []
    for f in conn.execute("SELECT * FROM findings WHERE run_id=? ORDER BY id", (case["last_run_id"] or "",)):
        f = dict(f)
        f["evidence"] = json.loads(f.pop("evidence_json"))
        out.append(f)
    return out


def summarize(case: dict, findings: list[dict]) -> dict:
    """Template-based explanation grounded only in stored findings; it never changes any result."""
    issues = [f for f in findings if f["outcome"] != "pass"]
    lines = [f"Case {case['id']} was evaluated against {case['ruleset_id']} v{case['ruleset_version']} "
             "(illustrative demo ruleset, not official AICTE requirements)."]
    by = {}
    for f in issues:
        by.setdefault(f["kind"], []).append(f)
    if not issues:
        lines.append("No compliance failures, anomaly indicators or verification issues were found by the automated "
                     "checks.")
    for kind, label in (("compliance", "Compliance findings"), ("processing", "Documents needing manual handling"),
                        ("verification", "Verification results needing follow-up"),
                        ("anomaly", "Anomaly indicators (for investigation only)")):
        for f in by.get(kind, []):
            lines.append(f"{label}: {f['reason']} [{f['id']}]")
    lines.append("This summary is advisory. Final scrutiny and decisions rest with authorized AICTE officials.")
    return {"generator": "deterministic-template", "llm_used": False, "text": lines}


def dashboard(conn) -> list[dict]:
    out = []
    for c in conn.execute("SELECT * FROM cases ORDER BY id"):
        c = dict(c)
        c.pop("form_json")
        run = c["last_run_id"] or ""
        q = lambda sql, run=run: conn.execute(sql, (run,)).fetchone()[0]  # noqa: E731
        c["open_deficiencies"] = q("SELECT COUNT(*) FROM findings WHERE run_id=? AND kind IN ('compliance','processing')"
                                   " AND outcome<>'pass' AND review_status IN ('open','evidence_requested','escalated')")
        c["anomaly_indicators"] = q("SELECT COUNT(*) FROM findings WHERE run_id=? AND kind='anomaly'")
        vs = conn.execute("SELECT status, COUNT(*) n FROM verifications v WHERE case_id=? AND requested_at=(SELECT"
                          " MAX(requested_at) FROM verifications v2 WHERE v2.case_id=v.case_id AND v2.document_id IS"
                          " v.document_id) GROUP BY status", (c["id"],)).fetchall()
        c["verification"] = {r["status"]: r["n"] for r in vs}
        last = conn.execute("SELECT ts, actor, action FROM audit_events WHERE case_id=? ORDER BY seq DESC LIMIT 1",
                            (c["id"],)).fetchone()
        c["last_activity"] = dict(last) if last else None
        c["documents"] = conn.execute("SELECT COUNT(*) FROM documents WHERE case_id=?", (c["id"],)).fetchone()[0]
        out.append(c)
    return out


def delete_case(conn: sqlite3.Connection, user: User, case_id: str) -> None:
    require(user, "delete_case")
    _case(conn, case_id)
    stored = [r[0] for r in conn.execute("SELECT stored_name FROM documents WHERE case_id=?", (case_id,))]
    conn.execute("DELETE FROM extracted_fields WHERE document_id IN (SELECT id FROM documents WHERE case_id=?)",
                 (case_id,))
    for t in ("findings", "verifications", "documents", "cases"):
        conn.execute(f"DELETE FROM {t} WHERE {'id' if t == 'cases' else 'case_id'}=?", (case_id,))
    from .config import settings
    for s in stored:
        (settings.upload_dir / s).unlink(missing_ok=True)
    audit.record(conn, user.name, user.role, "case_deleted", case_id, files_removed=len(stored))
