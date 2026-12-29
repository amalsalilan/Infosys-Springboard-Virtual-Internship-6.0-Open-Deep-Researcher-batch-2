from datetime import date

import pytest

from app.verification import MockIssuerProvider

REG = {"authorities": {"A": {"label": "A", "available": True}, "DOWN": {"label": "D", "available": False}},
       "records": {"R1": {"authority": "A", "holder": "Alpha Inst", "valid_until": "2030-01-01"},
                   "R2": {"authority": "A", "holder": "Alpha Inst", "valid_until": "2020-01-01"}},
       "pending": ["P1"]}
ON = date(2026, 12, 29)


@pytest.mark.parametrize("auth,ref,name,status", [
    ("A", "R1", "alpha inst.", "verified"),
    ("A", "R1", "Beta", "mismatch"),
    ("A", "R2", "Alpha Inst", "expired"),
    ("A", "P1", "Alpha Inst", "pending"),
    ("DOWN", "R1", "Alpha Inst", "source_unavailable"),
    ("A", "NOPE", "Alpha Inst", "manual_review_required"),
    ("A", None, "Alpha Inst", "manual_review_required"),
    ("UNKNOWN", "R1", "Alpha Inst", "manual_review_required"),
])
def test_statuses(auth, ref, name, status):
    r = MockIssuerProvider(REG).verify(auth, ref, name, ON)
    assert r.status == status and r.synthetic and r.detail.startswith("[SYNTHETIC]")
