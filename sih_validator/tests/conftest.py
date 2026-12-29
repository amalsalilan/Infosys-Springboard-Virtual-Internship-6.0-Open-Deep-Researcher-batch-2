import pytest
from fastapi.testclient import TestClient

from app import db, rules
from app.config import settings


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "evaluation_date", "2026-12-29")
    monkeypatch.setattr(settings, "demo_mode", True)
    rules.load_all.cache_clear()
    db.init_db()
    yield


@pytest.fixture
def client():
    from app.main import app
    with TestClient(app) as c:
        yield c


R = {"X-Demo-Token": "demo-reviewer-token"}
A = {"X-Demo-Token": "demo-admin-token"}
V = {"X-Demo-Token": "demo-viewer-token"}
