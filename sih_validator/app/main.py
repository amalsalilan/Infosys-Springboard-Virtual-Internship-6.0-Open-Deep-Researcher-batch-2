"""FastAPI entry point: JSON API + static reviewer UI."""

from __future__ import annotations

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import audit, db, documents, rules, seed, service
from .auth import DEMO_USERS, User, current_user, require
from .config import settings
from .timeutil import evaluation_date

app = FastAPI(title="SIH26261 Application Validation Workbench (prototype, decision support only)")


@app.on_event("startup")
def _startup() -> None:
    db.init_db()


@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; img-src 'self' blob: data:; "
                                               "style-src 'self'; script-src 'self'; frame-src 'self' blob:")
    return resp


class CaseIn(BaseModel):
    category: str
    institution_label: str = Field(min_length=3, max_length=120)
    form: dict[str, str] = {}
    ruleset_version: str | None = None


class ReasonIn(BaseModel):
    action: str
    reason: str = Field(max_length=1000)


class CorrectionIn(BaseModel):
    value: str = Field(max_length=200)
    reason: str = Field(max_length=500)


class ReviewIn(BaseModel):
    outcome: str
    note: str = Field(max_length=1000)


class AssignIn(BaseModel):
    reviewer: str = Field(max_length=60)


@app.get("/api/meta")
def meta():
    return {"demo_mode": settings.demo_mode, "evaluation_date": evaluation_date().isoformat(),
            "demo_users": [{"token": t, "name": n, "role": r} for t, (n, r) in DEMO_USERS.items()]
            if settings.demo_mode else [],
            "categories": rules.categories(),
            "rulesets": [{"version": v, "effective_from": rs["effective_from"], "source": rs["source"]}
                         for v, rs in rules.load_all().items()],
            "boundary": "Advisory decision support only. Findings are evidence-linked and subject to authorized "
                        "human review. Final regulatory decisions rest with AICTE officials.",
            "mocked": ["Issuing-authority verification (mock registry, synthetic)", "Demo identities"],
            "implemented": ["PDF text-layer extraction", "Deterministic rule checks", "Hash duplicate detection",
                            "Audit hash chain"]}


@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return {"name": user.name, "role": user.role}


@app.get("/api/rulesets/{version}")
def get_ruleset(version: str, user: User = Depends(current_user)):
    try:
        return rules.get(version)
    except KeyError as e:
        raise HTTPException(404, str(e)) from None


@app.get("/api/cases")
def list_cases(user: User = Depends(current_user)):
    with db.tx() as c:
        return service.dashboard(c)


@app.post("/api/cases", status_code=201)
def create_case(body: CaseIn, user: User = Depends(current_user)):
    with db.tx() as c:
        cid = service.create_case(c, user, body.category, body.institution_label, body.form, body.ruleset_version)
    return {"id": cid}


@app.get("/api/cases/{case_id}")
def get_case(case_id: str, user: User = Depends(current_user)):
    with db.tx() as c:
        case = service._case(c, case_id)
        rs = rules.get(case["ruleset_version"])
        findings = service.case_findings(c, case)
        return {"case": case,
                "ruleset": {"id": rs["ruleset_id"], "version": rs["version"], "source": rs["source"],
                            "effective_from": rs["effective_from"],
                            "rules": rules.rules_for(rs, case["category"]),
                            "document_types": {k: {"label": v["label"], "accepted_formats": v["accepted_formats"]}
                                               for k, v in rs["document_types"].items()}},
                "documents": service.documents_with_fields(c, case_id),
                "findings": findings,
                "verifications": db.rows(c.execute("SELECT * FROM verifications WHERE case_id=? ORDER BY requested_at",
                                                   (case_id,))),
                "audit": db.rows(c.execute("SELECT * FROM audit_events WHERE case_id=? ORDER BY seq", (case_id,))),
                "summary": service.summarize(case, findings)}


@app.post("/api/cases/{case_id}/documents", status_code=201)
async def upload(case_id: str, doc_type: str = Form(...), file: UploadFile = File(...),
                 user: User = Depends(current_user)):
    require(user, "upload")
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(413, "File too large")
    with db.tx() as c:
        return service.upload_document(c, user, case_id, doc_type, file.filename or "upload", file.content_type, data)


@app.get("/api/documents/{doc_id}/file")
def get_file(doc_id: str, user: User = Depends(current_user)):
    with db.tx() as c:
        d = c.execute("SELECT stored_name, media_type, original_name FROM documents WHERE id=?", (doc_id,)).fetchone()
    if not d:
        raise HTTPException(404, "Document not found")
    mt = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg"}[d["media_type"]]
    return Response(documents.load(d["stored_name"]), media_type=mt,
                    headers={"Content-Disposition": "inline; filename=\"document\"",
                             "Content-Security-Policy": "sandbox"})


@app.post("/api/cases/{case_id}/run-checks")
def run_checks(case_id: str, user: User = Depends(current_user)):
    with db.tx() as c:
        return {"run_id": service.run_checks(c, user, case_id)}


@app.post("/api/cases/{case_id}/verify")
def verify(case_id: str, user: User = Depends(current_user)):
    with db.tx() as c:
        return {"results": service.run_verification(c, user, case_id)}


@app.post("/api/findings/{finding_id}/action")
def finding_action(finding_id: str, body: ReasonIn, user: User = Depends(current_user)):
    with db.tx() as c:
        service.review_finding(c, user, finding_id, body.action, body.reason)
    return {"ok": True}


@app.post("/api/fields/{field_id}/correct")
def correct(field_id: int, body: CorrectionIn, user: User = Depends(current_user)):
    with db.tx() as c:
        service.correct_field(c, user, field_id, body.value, body.reason)
    return {"ok": True}


@app.post("/api/cases/{case_id}/review")
def review(case_id: str, body: ReviewIn, user: User = Depends(current_user)):
    with db.tx() as c:
        service.record_review(c, user, case_id, body.outcome, body.note)
    return {"ok": True}


@app.post("/api/cases/{case_id}/assign")
def assign(case_id: str, body: AssignIn, user: User = Depends(current_user)):
    with db.tx() as c:
        service.assign(c, user, case_id, body.reviewer)
    return {"ok": True}


@app.delete("/api/cases/{case_id}")
def delete(case_id: str, user: User = Depends(current_user)):
    with db.tx() as c:
        service.delete_case(c, user, case_id)
    return {"ok": True}


@app.get("/api/audit/verify")
def audit_verify(user: User = Depends(current_user)):
    with db.tx() as c:
        return audit.verify_chain(c)


@app.post("/api/admin/reset-demo")
def reset_demo(user: User = Depends(current_user)):
    require(user, "reset_demo")
    seed.reset_and_seed()
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(settings.static_dir / "index.html")


app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")
