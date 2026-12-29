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


def test_postgres_pool_and_timeout_defaults():
    import json
    import subprocess
    import sys

    code = """
import json, os, sqlalchemy
captured = []
sqlalchemy.event.listens_for = lambda *a, **kw: (lambda fn: fn)
sqlalchemy.create_engine = lambda url, **kw: captured.append(kw) or object()
for k in ("DB_POOL_SIZE","DB_MAX_OVERFLOW","DB_POOL_TIMEOUT","DB_STATEMENT_TIMEOUT_MS","DB_LOCK_TIMEOUT_MS"):
    os.environ.pop(k, None)
os.environ["DATABASE_URL"] = "postgresql://user:pass@localhost:5432/testdb"
import app.database
print(json.dumps(captured))
"""
    env = {**os.environ}
    out = subprocess.check_output([sys.executable, "-c", code], env=env, text=True)
    captured = json.loads(out)
    assert len(captured) == 2
    api_kw, pipe_kw = captured[0], captured[1]
    assert api_kw["pool_size"] == 5
    assert api_kw["max_overflow"] == 5
    assert api_kw["pool_timeout"] == 5
    assert "statement_timeout=15000" in api_kw["connect_args"]["options"]
    assert "lock_timeout=5000" in api_kw["connect_args"]["options"]
    assert "statement_timeout=0" in pipe_kw["connect_args"]["options"]
    assert "lock_timeout=0" in pipe_kw["connect_args"]["options"]


def test_postgres_pool_and_timeout_env_overrides():
    import json
    import subprocess
    import sys

    code = """
import json, os, sqlalchemy
captured = []
sqlalchemy.event.listens_for = lambda *a, **kw: (lambda fn: fn)
sqlalchemy.create_engine = lambda url, **kw: captured.append(kw) or object()
import app.database
print(json.dumps(captured))
"""
    env = {
        **os.environ,
        "DATABASE_URL": "postgresql://user:pass@localhost:5432/testdb",
        "DB_POOL_SIZE": "4",
        "DB_MAX_OVERFLOW": "3",
        "DB_POOL_TIMEOUT": "7",
        "DB_STATEMENT_TIMEOUT_MS": "20000",
        "DB_LOCK_TIMEOUT_MS": "2500",
    }
    out = subprocess.check_output([sys.executable, "-c", code], env=env, text=True)
    captured = json.loads(out)
    assert len(captured) == 2
    api_kw = captured[0]
    assert api_kw["pool_size"] == 4
    assert api_kw["max_overflow"] == 3
    assert api_kw["pool_timeout"] == 7
    assert "statement_timeout=20000" in api_kw["connect_args"]["options"]
    assert "lock_timeout=2500" in api_kw["connect_args"]["options"]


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
