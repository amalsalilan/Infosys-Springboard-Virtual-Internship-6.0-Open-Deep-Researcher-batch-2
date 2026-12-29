from datetime import date

import pytest

from app import rules


def test_selects_latest_effective_version():
    assert rules.select("NEW_INSTITUTION_DEMO", date(2026, 6, 1))["version"] == "1.1.0"
    assert rules.select("NEW_INSTITUTION_DEMO", date(2025, 6, 1))["version"] == "1.0.0"


def test_explicit_version_and_unknown():
    assert rules.select("NEW_INSTITUTION_DEMO", date(2026, 6, 1), "1.0.0")["version"] == "1.0.0"
    with pytest.raises(KeyError):
        rules.select("NEW_INSTITUTION_DEMO", date(2024, 1, 1))
    with pytest.raises(KeyError):
        rules.get("9.9.9")


def test_rules_have_required_metadata_and_disclaimer():
    for rs in rules.load_all().values():
        assert "NOT official" in rs["source"]
        for cat in rs["categories"]:
            for r in rules.rules_for(rs, cat):
                assert {"id", "description", "required", "accepted_doc_types", "checks", "version"} <= r.keys()


def test_v1_0_lacks_photo_rule():
    ids = lambda v: {r["id"] for r in rules.rules_for(rules.get(v), "NEW_INSTITUTION_DEMO")}  # noqa: E731
    assert "R-DEMO-005" not in ids("1.0.0") and "R-DEMO-005" in ids("1.1.0")
