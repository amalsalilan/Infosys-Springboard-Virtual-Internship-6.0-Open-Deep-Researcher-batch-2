from app import db
from app.audit import verify_chain
from app.synthetic import make_pdf
from tests.conftest import A, R, V

NAME = "Synthetic Test Institute"


def make_case(client, h=R):
    r = client.post("/api/cases", headers=h, json={"category": "NEW_INSTITUTION_DEMO", "institution_label": NAME,
                                                     "form": {"institution_name": NAME, "trust_reg_no": "TR-SYN-0001"}})
    return r


def up(client, cid, doc_type, data, name="d.pdf", h=R):
    return client.post(f"/api/cases/{cid}/documents", headers=h, data={"doc_type": doc_type},
                       files={"file": (name, data, "application/pdf")})


def test_auth_required_and_roles_enforced_server_side(client):
    assert client.get("/api/cases").status_code == 401
    assert client.get("/api/cases", headers={"X-Demo-Token": "forged"}).status_code == 401
    assert make_case(client, V).status_code == 403
    cid = make_case(client).json()["id"]
    assert up(client, cid, "FIRE_NOC", make_pdf(["x"]), h=V).status_code == 403
    assert client.post("/api/admin/reset-demo", headers=R).status_code == 403
    assert client.post(f"/api/cases/{cid}/run-checks", headers=V).status_code == 403


def test_end_to_end_with_audit(client):
    cid = make_case(client).json()["id"]
    assert "synthetic" in client.get(f"/api/cases/{cid}", headers=R).json()["case"]["institution_label"].lower()
    pdf = make_pdf(["Institution Name: " + NAME, "Certificate No: FNOC-X", "Valid Until: 2020-01-01"])
    assert up(client, cid, "FIRE_NOC", pdf).status_code == 201
    assert up(client, cid, "FIRE_NOC", b"MZ", name="x.exe").status_code == 415
    client.post(f"/api/cases/{cid}/verify", headers=R)
    d = client.get(f"/api/cases/{cid}", headers=R).json()
    fire = [f for f in d["findings"] if f["rule_id"] == "R-DEMO-004"][0]
    assert fire["outcome"] == "fail" and fire["evidence"][0]["page"] == 1
    assert any(f["rule_id"] == "R-DEMO-003" and f["outcome"] == "fail" for f in d["findings"])  # missing plan
    assert any(f["kind"] == "verification" for f in d["findings"])

    # Reason required; high-severity fail cannot be resolved by reviewer, only by admin.
    url = f"/api/findings/{fire['id']}/action"
    assert client.post(url, headers=R, json={"action": "resolve", "reason": ""}).status_code == 400
    assert client.post(url, headers=R, json={"action": "resolve", "reason": "looks fine"}).status_code == 403
    assert client.post(url, headers=R, json={"action": "request_evidence", "reason": "need renewed NOC"}).status_code == 200
    assert client.get(f"/api/cases/{cid}", headers=R).json()["case"]["status"] == "evidence_requested"
    # Cannot mark preliminary review complete with open findings.
    assert client.post(f"/api/cases/{cid}/review", headers=R,
                       json={"outcome": "preliminary_review_complete", "note": "done done"}).status_code == 409

    # Field correction keeps original OCR output.
    fld = [f for doc in d["documents"] for f in doc["fields"] if f["field"] == "valid_until"][0]
    assert client.post(f"/api/fields/{fld['id']}/correct", headers=R, json={"value": "2031-01-01", "reason": ""}
                       ).status_code == 400
    assert client.post(f"/api/fields/{fld['id']}/correct", headers=R,
                       json={"value": "2031-01-01", "reason": "read from original"}).status_code == 200
    f2 = [f for doc in client.get(f"/api/cases/{cid}", headers=R).json()["documents"] for f in doc["fields"]
          if f["id"] == fld["id"]][0]
    assert f2["ocr_value"] == "2020-01-01" and f2["value"] == "2031-01-01" and f2["corrected_by"] == "reviewer.demo"

    actions = [a["action"] for a in client.get(f"/api/cases/{cid}", headers=R).json()["audit"]]
    for a in ["case_created", "document_uploaded", "fields_extracted", "upload_rejected", "verification_requested",
              "checks_run", "finding_evidence_requested", "field_corrected"]:
        assert a in actions, a
    ev = [a for a in client.get(f"/api/cases/{cid}", headers=R).json()["audit"] if a["action"] == "checks_run"][0]
    assert ev["ruleset"] == "DEMO-ILLUSTRATIVE@1.1.0" and ev["actor"] == "reviewer.demo"
    assert client.get("/api/audit/verify", headers=R).json()["ok"]


def test_duplicate_hash_signal_across_cases(client):
    pdf = make_pdf(["Institution Name: " + NAME, "Document No: L1", "Survey No: S", "Area (acres): 3"])
    a = make_case(client).json()["id"]
    b = make_case(client).json()["id"]
    up(client, a, "LAND_DOC", pdf)
    up(client, b, "LAND_DOC", pdf)
    client.post(f"/api/cases/{b}/run-checks", headers=R)
    f = [x for x in client.get(f"/api/cases/{b}", headers=R).json()["findings"] if x["rule_id"] == "ANOM-DUP-HASH"]
    assert f and f[0]["kind"] == "anomaly" and "not proof" in f[0]["reason"]


def test_ocr_failure_routes_to_manual_review(client):
    cid = make_case(client).json()["id"]
    r = up(client, cid, "FIRE_NOC", b"%PDF-1.4\n%broken")
    assert r.json()["status"]["processing_status"] == "manual_review"
    client.post(f"/api/cases/{cid}/run-checks", headers=R)
    fs = client.get(f"/api/cases/{cid}", headers=R).json()["findings"]
    assert any(f["rule_id"] == "SYS-INTAKE" for f in fs)
    assert [f for f in fs if f["rule_id"] == "R-DEMO-004"][0]["outcome"] == "needs_review"


def test_audit_is_append_only_and_chain_detects_edits(client):
    make_case(client)
    with db.tx() as c:
        try:
            c.execute("UPDATE audit_events SET actor='x'")
            raise AssertionError("update allowed")
        except Exception as e:
            assert "append-only" in str(e)
    with db.tx() as c:
        c.execute("DROP TRIGGER audit_no_update")
        c.execute("UPDATE audit_events SET actor='mallory' WHERE seq=1")
        assert verify_chain(c)["ok"] is False


def test_admin_reset_seeds_five_cases(client):
    assert client.post("/api/admin/reset-demo", headers=A).status_code == 200
    ids = [c["id"] for c in client.get("/api/cases", headers=R).json()]
    assert ids == [f"CASE-SYN-00{i}" for i in range(1, 6)]
