import importlib
import os

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError


def _get_test_db_url() -> str:
    url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not url:
        if os.getenv("CI", "").lower() == "true":
            pytest.fail("TEST_DATABASE_URL must be set in CI")
        pytest.skip("TEST_DATABASE_URL not set; skipping Postgres integration test locally")
    return url


def _reload_db_with_timeouts(monkeypatch, stmt_ms: int = 500, lock_ms: int = 300):
    url = _get_test_db_url()
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DB_STATEMENT_TIMEOUT_MS", str(stmt_ms))
    monkeypatch.setenv("DB_LOCK_TIMEOUT_MS", str(lock_ms))
    monkeypatch.setenv("DB_POOL_SIZE", "2")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "2")
    import app.database as db_mod
    return importlib.reload(db_mod)


def test_show_timeouts_new_and_reused_connection(monkeypatch):
    db_mod = _reload_db_with_timeouts(monkeypatch, stmt_ms=500, lock_ms=300)
    try:
        with db_mod.engine.connect() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar() == "500ms"
            assert conn.execute(text("SHOW lock_timeout")).scalar() == "300ms"
            conn.rollback()
        # Reused pooled connection
        with db_mod.engine.connect() as conn:
            assert conn.execute(text("SHOW statement_timeout")).scalar() == "500ms"
            assert conn.execute(text("SHOW lock_timeout")).scalar() == "300ms"
    finally:
        db_mod.engine.dispose()
        db_mod.pipeline_engine.dispose()


def test_pg_sleep_cancelled_and_connection_reusable(monkeypatch):
    db_mod = _reload_db_with_timeouts(monkeypatch, stmt_ms=400, lock_ms=300)
    try:
        with pytest.raises(OperationalError) as exc_info:
            with db_mod.engine.connect() as conn:
                conn.execute(text("SELECT pg_sleep(2)"))
        assert "statement timeout" in str(exc_info.value).lower()
        # Connection must remain usable after timeout cancellation
        with db_mod.engine.connect() as conn:
            assert conn.execute(text("SELECT 1")).scalar() == 1
    finally:
        db_mod.engine.dispose()
        db_mod.pipeline_engine.dispose()


def test_blocked_lock_fails_at_lock_timeout(monkeypatch):
    db_mod = _reload_db_with_timeouts(monkeypatch, stmt_ms=5000, lock_ms=300)
    try:
        with db_mod.pipeline_engine.begin() as setup_conn:
            setup_conn.execute(text("CREATE TABLE IF NOT EXISTS _pg_lock_test (id INT PRIMARY KEY)"))
            setup_conn.execute(text("INSERT INTO _pg_lock_test (id) VALUES (1) ON CONFLICT DO NOTHING"))

        with db_mod.pipeline_engine.connect() as holder:
            holder_tx = holder.begin()
            holder.execute(text("LOCK TABLE _pg_lock_test IN ACCESS EXCLUSIVE MODE"))
            try:
                with pytest.raises(OperationalError) as exc_info:
                    with db_mod.engine.connect() as waiter:
                        waiter.execute(text("SELECT id FROM _pg_lock_test"))
                assert "lock timeout" in str(exc_info.value).lower()
            finally:
                holder_tx.rollback()
    finally:
        with db_mod.pipeline_engine.begin() as cleanup_conn:
            cleanup_conn.execute(text("DROP TABLE IF EXISTS _pg_lock_test"))
        db_mod.engine.dispose()
        db_mod.pipeline_engine.dispose()


def test_pipeline_session_not_cut_off_after_commit(monkeypatch):
    db_mod = _reload_db_with_timeouts(monkeypatch, stmt_ms=300, lock_ms=200)
    try:
        with db_mod.PipelineSessionLocal() as session:
            assert session.execute(text("SHOW statement_timeout")).scalar() == "0"
            assert session.execute(text("SHOW lock_timeout")).scalar() == "0"
            session.commit()
            assert session.execute(text("SHOW statement_timeout")).scalar() == "0"
            assert session.execute(text("SELECT pg_sleep(0.5)")).scalar() in (None, "")
    finally:
        db_mod.engine.dispose()
        db_mod.pipeline_engine.dispose()
