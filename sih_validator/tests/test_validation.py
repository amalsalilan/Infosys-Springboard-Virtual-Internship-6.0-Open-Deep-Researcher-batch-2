from datetime import date

from app import rules, validation

RS = rules.get("1.1.0")
RULES = rules.rules_for(RS, "NEW_INSTITUTION_DEMO")
ON = date(2026, 12, 29)
NAME = "Synthetic Institute X"


def doc(doc_type, fields, status="accepted", did=None, conf=0.95, **kw):
    return {"id": did or doc_type, "doc_type": doc_type, "original_name": f"{doc_type}.pdf", "sha256": "ab" * 32,
            "processing_status": status, "processing_reason": None if status == "accepted" else "corrupt",
            "width": kw.get("width"), "height": kw.get("height"),
            "fields": [{"field": k, "value": v, "confidence": conf, "page": 1, "excerpt": f"{k}: {v}", "bbox": None}
                       for k, v in fields.items()]}


def full_docs(**over):
    d = {
        "TRUST_REG_CERT": doc("TRUST_REG_CERT", {"institution_name": NAME, "reg_no": "TR-SYN-0001"}),
        "LAND_DOC": doc("LAND_DOC", {"institution_name": NAME, "survey_no": "S1", "area_acres": "10"}),
        "BUILDING_PLAN": doc("BUILDING_PLAN", {"institution_name": NAME, "approval_no": "B1"}),
        "FIRE_NOC": doc("FIRE_NOC", {"institution_name": NAME, "certificate_no": "F1", "valid_until": "2030-01-01"}),
    }
    d.update(over)
    return [v for v in d.values() if v is not None]


CASE = {"form": {"institution_name": NAME, "trust_reg_no": "TR-SYN-0001"}}


def by_rule(fs):
    return {(f["rule_id"], f["outcome"]) for f in fs}


def test_complete_case_all_pass():
    fs = validation.evaluate(CASE, RULES, full_docs(), ON)
    assert all(f["outcome"] == "pass" for f in fs), [f["reason"] for f in fs if f["outcome"] != "pass"]
    assert all(f["rule_version"] and f["next_step"] for f in fs)


def test_missing_required_document():
    fs = validation.evaluate(CASE, RULES, full_docs(BUILDING_PLAN=None), ON)
    assert ("R-DEMO-003", "fail") in by_rule(fs)


def test_expired_and_boundary_date():
    exp = doc("FIRE_NOC", {"institution_name": NAME, "certificate_no": "F1", "valid_until": "2026-12-28"})
    assert ("R-DEMO-004", "fail") in by_rule(validation.evaluate(CASE, RULES, full_docs(FIRE_NOC=exp), ON))
    today = doc("FIRE_NOC", {"institution_name": NAME, "certificate_no": "F1", "valid_until": "2026-12-29"})
    assert ("R-DEMO-004", "pass") in by_rule(validation.evaluate(CASE, RULES, full_docs(FIRE_NOC=today), ON))


def test_unparseable_date_needs_review():
    bad = doc("FIRE_NOC", {"institution_name": NAME, "certificate_no": "F1", "valid_until": "next year"})
    assert ("R-DEMO-004", "needs_review") in by_rule(validation.evaluate(CASE, RULES, full_docs(FIRE_NOC=bad), ON))


def test_format_violation():
    bad = doc("TRUST_REG_CERT", {"institution_name": NAME, "reg_no": "TR-0001"})
    fs = validation.evaluate({"form": {**CASE["form"], "trust_reg_no": "TR-0001"}}, RULES, full_docs(TRUST_REG_CERT=bad), ON)
    assert any(f["rule_id"] == "R-DEMO-001" and "format" in f["reason"] for f in fs)


def test_cross_document_mismatch_cites_both_documents():
    other = doc("LAND_DOC", {"institution_name": "Other Trust", "survey_no": "S1", "area_acres": "10"})
    fs = validation.evaluate(CASE, RULES, full_docs(LAND_DOC=other), ON)
    x = [f for f in fs if f["rule_id"] == "X-DEMO-001"][0]
    assert x["outcome"] == "fail" and len({e["document_id"] for e in x["evidence"]}) >= 2


def test_low_confidence_routes_to_review_not_pass():
    low = doc("BUILDING_PLAN", {"institution_name": NAME, "approval_no": "B1"}, conf=0.5)
    fs = validation.evaluate(CASE, RULES, full_docs(BUILDING_PLAN=low), ON)
    assert ("R-DEMO-003", "needs_review") in by_rule(fs) and ("R-DEMO-003", "pass") not in by_rule(fs)


def test_unreadable_document_routes_to_review():
    bad = doc("FIRE_NOC", {}, status="manual_review")
    assert ("R-DEMO-004", "needs_review") in by_rule(validation.evaluate(CASE, RULES, full_docs(FIRE_NOC=bad), ON))


def test_small_photo_flagged_for_more_evidence():
    p = doc("INFRA_PHOTO", {}, width=300, height=200)
    fs = validation.evaluate(CASE, RULES, full_docs() + [p], ON)
    f = [f for f in fs if f["rule_id"] == "R-DEMO-005"][0]
    assert f["outcome"] == "needs_review" and "cannot establish" in f["reason"]


def test_anomaly_wording_is_not_an_accusation():
    a = validation.anomaly("ANOM-DUP-HASH", "medium", "dup", "X", [], "n")
    assert a["kind"] == "anomaly" and a["outcome"] == "indicator" and "not proof" in a["reason"]
