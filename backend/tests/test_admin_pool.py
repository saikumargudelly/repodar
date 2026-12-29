from fastapi.testclient import TestClient
import os
import pytest

from app.main import app
from app.database import engine

def test_db_pool_status_unauthorized():
    client = TestClient(app)
    resp = client.get("/admin/db-pool-status")
    assert resp.status_code == 403

def test_db_pool_status_authorized(monkeypatch):
    monkeypatch.setenv("ADMIN_SECRET_KEY", "testsecret")
    client = TestClient(app)
    resp = client.get("/admin/db-pool-status", headers={"X-Admin-Key": "testsecret"})
    assert resp.status_code == 200
    data = resp.json()
    assert "pool_type" in data
    assert "checked_out" in data
    assert "pool_size" in data
    assert "overflow" in data
    assert "active_details" in data


def test_postgres_pool_and_timeout_defaults(monkeypatch):
    import importlib
    import sqlalchemy
    import app.database as db_mod

    orig_engine = db_mod.engine
    orig_pipeline_engine = db_mod.pipeline_engine
    orig_session = db_mod.SessionLocal
    orig_pipeline_session = db_mod.PipelineSessionLocal
    orig_base = db_mod.Base
    captured = []

    def fake_create_engine(url, **kwargs):
        captured.append((url, kwargs))
        return orig_engine

    for key in (
        "DB_POOL_SIZE",
        "DB_MAX_OVERFLOW",
        "DB_POOL_TIMEOUT",
        "DB_STATEMENT_TIMEOUT_MS",
        "DB_LOCK_TIMEOUT_MS",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
    monkeypatch.setattr(sqlalchemy, "create_engine", fake_create_engine)

    try:
        importlib.reload(db_mod)
        assert len(captured) == 2
        api_kw = captured[0][1]
        pipe_kw = captured[1][1]
        assert api_kw["pool_size"] == 5
        assert api_kw["max_overflow"] == 5
        assert api_kw["pool_timeout"] == 5
        assert "statement_timeout=15000" in api_kw["connect_args"]["options"]
        assert "lock_timeout=5000" in api_kw["connect_args"]["options"]
        assert "statement_timeout=0" in pipe_kw["connect_args"]["options"]
        assert "lock_timeout=0" in pipe_kw["connect_args"]["options"]
    finally:
        db_mod.engine = orig_engine
        db_mod.pipeline_engine = orig_pipeline_engine
        db_mod.SessionLocal = orig_session
        db_mod.PipelineSessionLocal = orig_pipeline_session
        db_mod.Base = orig_base


def test_postgres_pool_and_timeout_env_overrides(monkeypatch):
    import importlib
    import sqlalchemy
    import app.database as db_mod

    orig_engine = db_mod.engine
    orig_pipeline_engine = db_mod.pipeline_engine
    orig_session = db_mod.SessionLocal
    orig_pipeline_session = db_mod.PipelineSessionLocal
    orig_base = db_mod.Base
    captured = []

    def fake_create_engine(url, **kwargs):
        captured.append((url, kwargs))
        return orig_engine

    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
    monkeypatch.setenv("DB_POOL_SIZE", "4")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "3")
    monkeypatch.setenv("DB_POOL_TIMEOUT", "7")
    monkeypatch.setenv("DB_STATEMENT_TIMEOUT_MS", "20000")
    monkeypatch.setenv("DB_LOCK_TIMEOUT_MS", "2500")
    monkeypatch.setattr(sqlalchemy, "create_engine", fake_create_engine)

    try:
        importlib.reload(db_mod)
        assert len(captured) == 2
        api_kw = captured[0][1]
        assert api_kw["pool_size"] == 4
        assert api_kw["max_overflow"] == 3
        assert api_kw["pool_timeout"] == 7
        assert "statement_timeout=20000" in api_kw["connect_args"]["options"]
        assert "lock_timeout=2500" in api_kw["connect_args"]["options"]
    finally:
        db_mod.engine = orig_engine
        db_mod.pipeline_engine = orig_pipeline_engine
        db_mod.SessionLocal = orig_session
        db_mod.PipelineSessionLocal = orig_pipeline_session
        db_mod.Base = orig_base


def test_pipeline_modules_use_pipeline_session():
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "app"
    pipeline_files = [
        "services/ingestion.py",
        "services/scoring.py",
        "services/commit_activity.py",
        "services/explanation.py",
        "services/github_search.py",
        "services/notification_service.py",
        "services/releases.py",
        "services/social_mentions.py",
        "services/weekly_snapshots.py",
        "seed/seeder.py",
        "seed/cleanup_categories.py",
        "routers/admin.py",
        "main.py",
    ]
    for rel in pipeline_files:
        text = (root / rel).read_text()
        assert "from app.database import SessionLocal" not in text, (
            f"{rel} still imports API SessionLocal instead of PipelineSessionLocal"
        )
