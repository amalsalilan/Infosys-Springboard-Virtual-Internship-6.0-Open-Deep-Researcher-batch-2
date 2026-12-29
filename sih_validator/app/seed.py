"""Demo reset + seed. Wipes data/ (database and uploads) and creates five SYNTHETIC cases."""

from __future__ import annotations

import json
import shutil

from . import db, service
from .auth import User
from .config import settings
from .synthetic import make_image, make_pdf

SEED_USER = User("seed.system", "admin")
REVIEWER = User("reviewer.demo", "reviewer")


def _trust(name, reg):
    return make_pdf(["Document Type: Trust Registration Certificate", f"Institution Name: {name}",
                     f"Registration No: {reg}", "Issued On: 2019-04-12",
                     "Issuing Authority: Synthetic Registrar of Societies (DEMO)"])


def _land(name, docno, survey="SY-114/2", area="12.5", label="Institution Name"):
    return make_pdf(["Document Type: Land Lease Deed", f"{label}: {name}", f"Document No: {docno}",
                     f"Survey No: {survey}", f"Area (acres): {area}",
                     "Issuing Authority: Synthetic Land Records Office (DEMO)"])


def _plan(name, no):
    return make_pdf(["Document Type: Building Plan Approval", f"Institution Name: {name}", f"Approval No: {no}",
                     "Approved On: 2021-08-01", "Issuing Authority: Synthetic Town Planning Dept (DEMO)"])


def _fire(name, no, valid, label="Institution Name"):
    return make_pdf(["Document Type: Fire Safety NOC", f"{label}: {name}", f"Certificate No: {no}",
                     f"Valid Until: {valid}", "Issuing Authority: Synthetic State Fire Services (DEMO)"])


def _pollution(name, no, valid):
    return make_pdf(["Document Type: Pollution Control Consent", f"Institution Name: {name}", f"Consent No: {no}",
                     f"Valid Until: {valid}", "Issuing Authority: Synthetic Pollution Control Board (DEMO)"])


ALPHA = "Synthetic Institute of Technology Alpha"
SHARED_LAND = _land(ALPHA, "LAND-SYN-1001")

CASES = [
    {"id": "CASE-SYN-001", "title": "Complete item", "name": ALPHA, "reg": "TR-SYN-1001", "submitted": "2026-11-02",
     "docs": [("TRUST_REG_CERT", "trust_alpha.pdf", _trust(ALPHA, "TR-SYN-1001")),
              ("LAND_DOC", "land_alpha.pdf", SHARED_LAND),
              ("BUILDING_PLAN", "plan_alpha.pdf", _plan(ALPHA, "BPA-SYN-1001")),
              ("FIRE_NOC", "fire_alpha.pdf", _fire(ALPHA, "FNOC-SYN-1001", "2030-12-31")),
              ("INFRA_PHOTO", "classroom_alpha.jpg", make_image("Classroom block A (synthetic)"))]},
    {"id": "CASE-SYN-002", "title": "Missing + expired document", "name": "Synthetic College of Engineering Beta",
     "reg": "TR-SYN-2002", "submitted": "2026-11-09",
     "docs": [("TRUST_REG_CERT", "trust_beta.pdf", _trust("Synthetic College of Engineering Beta", "TR-SYN-2002")),
              ("LAND_DOC", "land_beta.pdf", _land("Synthetic College of Engineering Beta", "LAND-SYN-2002")),
              ("FIRE_NOC", "fire_beta.pdf", _fire("Synthetic College of Engineering Beta", "FNOC-SYN-2002",
                                                   "2024-06-30"))]},
    {"id": "CASE-SYN-003", "title": "Cross-document mismatch", "name": "Synthetic Polytechnic Gamma",
     "reg": "TR-SYN-3030", "submitted": "2026-11-15",
     "docs": [("TRUST_REG_CERT", "trust_gamma.pdf", _trust("Synthetic Polytechnic Gamma", "TR-SYN-3003")),
              ("LAND_DOC", "land_gamma.pdf", _land("Synthetic Gamma Educational Trust", "LAND-SYN-3003")),
              ("BUILDING_PLAN", "plan_gamma.pdf", _plan("Synthetic Polytechnic Gamma", "BPA-SYN-3003")),
              ("FIRE_NOC", "fire_gamma.pdf", _fire("Synthetic Polytechnic Gamma", "FNOC-SYN-3003", "2029-03-31"))]},
    {"id": "CASE-SYN-004", "title": "Duplicate document signal", "name": "Synthetic Institute of Management Delta",
     "reg": "TR-SYN-4004", "submitted": "2026-11-20",
     "docs": [("TRUST_REG_CERT", "trust_delta.pdf", _trust("Synthetic Institute of Management Delta", "TR-SYN-4004")),
              ("LAND_DOC", "land_delta.pdf", SHARED_LAND),
              ("BUILDING_PLAN", "plan_delta.pdf", _plan("Synthetic Institute of Management Delta", "BPA-SYN-4004")),
              ("FIRE_NOC", "fire_delta.pdf", _fire("Synthetic Institute of Management Delta", "FNOC-SYN-4004",
                                                    "2029-12-31"))]},
    {"id": "CASE-SYN-005", "title": "Pending / unavailable verification + low confidence + unreadable",
     "name": "Synthetic School of Design Epsilon", "reg": "TR-SYN-5005", "submitted": "2026-12-01",
     "docs": [("TRUST_REG_CERT", "trust_epsilon.pdf", _trust("Synthetic School of Design Epsilon", "TR-SYN-5005")),
              ("LAND_DOC", "land_epsilon.pdf", _land("Synthetic School of Design Epsilon", "LAND-SYN-5005")),
              ("BUILDING_PLAN", "plan_epsilon.pdf", _plan("Synthetic School of Design Epsilon", "BPA-SYN-5005")),
              ("FIRE_NOC", "fire_epsilon.pdf", _fire("Synthetic School of Design Epsilon", "FNOC-SYN-5005",
                                                      "2028-05-31", label="Inst. Name")),
              ("POLLUTION_CONSENT", "pollution_epsilon.pdf",
               _pollution("Synthetic School of Design Epsilon", "PCB-SYN-5005", "2028-12-31")),
              ("INFRA_PHOTO", "lab_epsilon.jpg", make_image("Lab (low resolution synthetic)", size=(400, 300))),
              ("FIRE_NOC", "fire_epsilon_scan_corrupt.pdf", b"%PDF-1.4\n%corrupt synthetic sample\n")]},
]


def reset_and_seed() -> None:
    if settings.data_dir.exists():
        shutil.rmtree(settings.data_dir)
    db.init_db()
    with db.tx() as c:
        for spec in CASES:
            service.create_case(c, SEED_USER, "NEW_INSTITUTION_DEMO", spec["name"],
                                {"institution_name": spec["name"], "trust_reg_no": spec["reg"],
                                 "district": "Synthetic District", "proposed_intake": "120"},
                                case_id=spec["id"], submitted_at=spec["submitted"])
            c.execute("UPDATE cases SET reviewer=? WHERE id=?", (REVIEWER.name, spec["id"]))
            for doc_type, fname, data in spec["docs"]:
                service.upload_document(c, REVIEWER, spec["id"], doc_type, fname,
                                        "image/jpeg" if fname.endswith(".jpg") else "application/pdf", data)
            service.run_checks(c, REVIEWER, spec["id"])
            if spec["id"] != "CASE-SYN-002":
                service.run_verification(c, REVIEWER, spec["id"])
        # Re-run so cross-case signals (e.g. duplicate hashes) appear on earlier cases too.
        for spec in CASES:
            service.run_checks(c, REVIEWER, spec["id"])
    (settings.data_dir / "SEEDED.json").write_text(json.dumps([c["id"] for c in CASES]))


if __name__ == "__main__":
    reset_and_seed()
    print(f"Seeded {len(CASES)} synthetic cases into {settings.data_dir}")  # noqa: T201
