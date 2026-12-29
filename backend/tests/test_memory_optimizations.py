import asyncio
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.metrics import BackendMetrics
from app.middleware import LoggingMiddleware
from app.models import ComputedMetric, DailyMetric, Repository
from app.services.ecosystem import EcosystemStrengthScorer
from app.services.research_intelligence import ResearchScorer
from app.services.scoring import (
    compute_category_growth,
    compute_sustainability_score,
    compute_trend_score,
    run_daily_scoring,
)


def test_backend_metrics_groups_unmatched_and_matched_routes():
    BackendMetrics.api_latencies.clear()

    mini_app = FastAPI()
    mini_app.add_middleware(LoggingMiddleware)

    @mini_app.get("/repos/{owner}/{name}")
    def get_repo(owner: str, name: str):
        return {"owner": owner, "name": name}

    client = TestClient(mini_app)
    r1 = client.get("/repos/octocat/hello-world")
    r2 = client.get("/repos/torvalds/linux")
    r3 = client.get("/nonexistent/probe/1")
    r4 = client.get("/wp-admin/random-path")

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r3.status_code == 404
    assert r4.status_code == 404

    assert "/repos/{owner}/{name}" in BackendMetrics.api_latencies
    assert len(BackendMetrics.api_latencies["/repos/{owner}/{name}"]) == 2
    assert "__unmatched__" in BackendMetrics.api_latencies
    assert len(BackendMetrics.api_latencies["__unmatched__"]) == 2
    assert "/repos/octocat/hello-world" not in BackendMetrics.api_latencies
    assert "/wp-admin/random-path" not in BackendMetrics.api_latencies


def test_run_daily_scoring_200_repo_chunking_matches_direct_scores(patch_session, monkeypatch):
    import app.services.scoring as scoring_mod

    monkeypatch.setattr(scoring_mod, "SessionLocal", patch_session)
    db = patch_session()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    yesterday = now - timedelta(days=1)

    total_repos = 215  # Spans 2 chunks (200 + 15)
    expected = {}
    for i in range(total_repos):
        repo_id = f"repo-{i:04d}"
        age_days = 30 + (i % 90)
        repo = Repository(
            id=repo_id,
            owner="owner",
            name=f"proj-{i}",
            category="AI Agents",
            is_active=True,
            stars_snapshot=100 + i * 5,
            age_days=age_days,
            github_url=f"https://github.com/owner/proj-{i}",
        )
        db.add(repo)
        dm1 = DailyMetric(
            repo_id=repo_id,
            captured_at=yesterday,
            stars=100 + i * 5,
            forks=10 + i,
            contributors=5,
            open_issues=2,
            open_prs=1,
            merged_prs=3,
            releases=1,
            daily_star_delta=5,
            daily_fork_delta=1,
            daily_pr_delta=1,
            commit_count=50,
            daily_commit_delta=2,
        )
        dm2 = DailyMetric(
            repo_id=repo_id,
            captured_at=now,
            stars=110 + i * 5,
            forks=11 + i,
            contributors=6,
            open_issues=2,
            open_prs=1,
            merged_prs=4,
            releases=1,
            daily_star_delta=10,
            daily_fork_delta=1,
            daily_pr_delta=1,
            commit_count=55,
            daily_commit_delta=5,
        )
        db.add_all([dm1, dm2])

        df = [
            {
                "day": yesterday.date(),
                "stars": dm1.stars,
                "forks": dm1.forks,
                "contributors": dm1.contributors,
                "open_issues": dm1.open_issues,
                "open_prs": dm1.open_prs,
                "merged_prs": dm1.merged_prs,
                "releases": dm1.releases,
                "daily_star_delta": dm1.daily_star_delta,
                "daily_fork_delta": dm1.daily_fork_delta,
                "daily_pr_delta": dm1.daily_pr_delta,
                "commit_count": dm1.commit_count,
                "daily_commit_delta": dm1.daily_commit_delta,
            },
            {
                "day": now.date(),
                "stars": dm2.stars,
                "forks": dm2.forks,
                "contributors": dm2.contributors,
                "open_issues": dm2.open_issues,
                "open_prs": dm2.open_prs,
                "merged_prs": dm2.merged_prs,
                "releases": dm2.releases,
                "daily_star_delta": dm2.daily_star_delta,
                "daily_fork_delta": dm2.daily_fork_delta,
                "daily_pr_delta": dm2.daily_pr_delta,
                "commit_count": dm2.commit_count,
                "daily_commit_delta": dm2.daily_commit_delta,
            },
        ]
        expected[repo_id] = (
            compute_trend_score(df, age_days)["trend_score"],
            compute_sustainability_score(df, age_days)["sustainability_score"],
        )

    db.commit()
    db.close()

    summary = run_daily_scoring()
    assert summary["scored"] == total_repos
    assert summary["failed"] == 0

    verify_db = patch_session()
    cms = verify_db.query(ComputedMetric).all()
    assert len(cms) == total_repos
    for cm in cms:
        exp_trend, exp_sustain = expected[cm.repo_id]
        assert cm.trend_score == pytest.approx(exp_trend, abs=1e-6)
        assert cm.sustainability_score == pytest.approx(exp_sustain, abs=1e-4)

    cat_rows = compute_category_growth(days=7)
    assert len(cat_rows) == 1
    assert cat_rows[0]["category"] == "AI Agents"
    assert cat_rows[0]["repo_count"] == total_repos
    verify_db.close()


def test_ecosystem_strength_scorer_sql_aggregate_exact_match(db_session):
    r1 = Repository(
        id="eco-1",
        owner="o1",
        name="r1",
        category="Vector DBs",
        is_active=True,
        stars_snapshot=10000,
        age_days=100,
        has_ci_cd=True,
        has_tests=True,
        license_category="permissive",
        github_url="https://github.com/o1/r1",
    )
    r2 = Repository(
        id="eco-2",
        owner="o2",
        name="r2",
        category="Vector DBs",
        is_active=True,
        stars_snapshot=5000,
        age_days=50,
        has_ci_cd=False,
        has_tests=True,
        license_category="copyleft",
        github_url="https://github.com/o2/r2",
    )
    r_inactive = Repository(
        id="eco-3",
        owner="o3",
        name="r3",
        category="Vector DBs",
        is_active=False,
        stars_snapshot=99999,
        age_days=10,
        github_url="https://github.com/o3/r3",
    )
    db_session.add_all([r1, r2, r_inactive])
    db_session.commit()

    result = EcosystemStrengthScorer.calculate_category_strength("Vector DBs", db_session)

    # Compute expected manually via ResearchScorer
    repos = [r1, r2]
    proj_score = min(20, 2 * 1.5)
    total_stars = 15000
    star_score = min(30, (total_stars / 10000) * 5)
    avg_vel = ((10000 / 100) + (5000 / 50)) / 2
    vel_score = min(20, avg_vel * 2)
    avg_conf = sum(
        ResearchScorer.calculate_confidence_score({
            "stars": r.stars_snapshot,
            "velocity_proxy": r.stars_snapshot / r.age_days,
            "days_since_push": 0,
            "has_ci_cd": r.has_ci_cd,
            "has_tests": r.has_tests,
            "license_category": r.license_category,
            "readme_len": 2000,
        })["score"]
        for r in repos
    ) / 2
    expected_score = min(100, max(0, int(round(proj_score + star_score + vel_score + (avg_conf / 100.0) * 30))))

    assert result["score"] == expected_score
    assert result["metrics"]["active_projects"] == 2
    assert result["metrics"]["total_stars"] == 15000
    assert result["metrics"]["average_velocity"] == round(avg_vel, 2)

    empty_res = EcosystemStrengthScorer.calculate_category_strength("Nonexistent", db_session)
    assert empty_res["status"] == "Inactive"


def test_github_search_403_respects_retry_after_and_ratelimit_reset():
    from app.services import github_search

    class _FakeResp:
        def __init__(self, status, headers, payload=None):
            self.status = status
            self.headers = headers
            self._payload = payload or {}

        async def json(self):
            return self._payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    # Case 1: Retry-After header
    sleep_calls_1 = []
    responses_1 = [
        _FakeResp(403, {"Retry-After": "12"}),
        _FakeResp(200, {}, {"items": [{"full_name": "a/b"}]}),
    ]
    sess_1 = MagicMock()
    sess_1.get = MagicMock(side_effect=lambda *a, **kw: responses_1.pop(0))

    async def _fake_sleep_1(sec):
        sleep_calls_1.append(sec)

    async def _run_1():
        with patch.object(github_search._SEARCH_LIMITER, "acquire", AsyncMock()), \
             patch("app.services.github_search.asyncio.sleep", side_effect=_fake_sleep_1):
            return await github_search._search_api(sess_1, "ai agents")

    items_1 = asyncio.run(_run_1())
    assert items_1 == [{"full_name": "a/b"}]
    assert sleep_calls_1 == [12.0]

    # Case 2: X-RateLimit-Reset header with primary quota exhausted (capped at 60s)
    sleep_calls_2 = []
    future_reset = str(int(time.time()) + 300)
    responses_2 = [
        _FakeResp(403, {"X-RateLimit-Reset": future_reset, "X-RateLimit-Remaining": "0"}),
        _FakeResp(200, {}, {"items": [{"full_name": "c/d"}]}),
    ]
    sess_2 = MagicMock()
    sess_2.get = MagicMock(side_effect=lambda *a, **kw: responses_2.pop(0))

    async def _fake_sleep_2(sec):
        sleep_calls_2.append(sec)

    async def _run_2():
        with patch.object(github_search._SEARCH_LIMITER, "acquire", AsyncMock()), \
             patch("app.services.github_search.asyncio.sleep", side_effect=_fake_sleep_2):
            return await github_search._search_api(sess_2, "llm tools")

    items_2 = asyncio.run(_run_2())
    assert items_2 == [{"full_name": "c/d"}]
    assert sleep_calls_2 == [60.0]


def test_run_all_stream_subprocess_handoff_no_lock_collision(tmp_path, monkeypatch):
    """
    Verify /admin/run-all-stream resolves run_pipeline.py via Path(__file__).resolve()
    and hands off /tmp/repodar_pipeline.lock cleanly without self-collision.
    """
    import fcntl
    import os
    import sys
    from pathlib import Path
    from app.routers import admin as admin_router

    # 1. Verify resolved path points to backend/run_pipeline.py regardless of CWD
    resolved_script = Path(admin_router.__file__).resolve().parents[2] / "run_pipeline.py"
    assert resolved_script.is_file()
    assert resolved_script.name == "run_pipeline.py"

    # 2. Verify subprocess handoff: probe-and-release in admin.py must NOT collide
    # with a child subprocess acquiring /tmp/repodar_pipeline.lock.
    lock_path = "/tmp/repodar_pipeline.lock"
    child_script = tmp_path / "mock_pipeline.py"
    child_script.write_text(
        "import fcntl, os, sys\n"
        f"fd = os.open({lock_path!r}, os.O_CREAT | os.O_RDWR, 0o644)\n"
        "try:\n"
        "    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "except BlockingIOError:\n"
        "    print('LOCK_COLLISION', file=sys.stderr)\n"
        "    sys.exit(2)\n"
        "print('LOCK_ACQUIRED_OK', flush=True)\n"
        "fcntl.flock(fd, fcntl.LOCK_UN)\n"
        "os.close(fd)\n"
    )

    # Simulate cwd=/home/ubuntu/repodar/backend (or any cwd)
    monkeypatch.chdir(tmp_path)

    mini_app = FastAPI()
    mini_app.include_router(admin_router.router)

    # Patch Path(__file__).resolve().parents[2] / "run_pipeline.py" to point to child_script
    orig_create_subproc = asyncio.create_subprocess_exec

    async def _redirected_subproc(*args, **kwargs):
        new_args = list(args)
        if len(new_args) >= 2 and str(new_args[1]).endswith("run_pipeline.py"):
            assert Path(new_args[1]).is_absolute()
            new_args[1] = str(child_script)
        return await orig_create_subproc(*new_args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _redirected_subproc)

    monkeypatch.setenv("ADMIN_SECRET_KEY", "test-secret")
    client = TestClient(mini_app)
    resp = client.post(
        "/admin/run-all-stream?stream=true",
        headers={"X-Admin-Key": "test-secret"},
    )
    assert resp.status_code == 200
    body = resp.text
    assert "LOCK_ACQUIRED_OK" in body
    assert "LOCK_COLLISION" not in body
    assert '"exit_code": 0' in body


def test_run_all_stream_detached_inherits_stdio_no_pipe_deadlock(tmp_path, monkeypatch, capfd):
    """
    Verify non-streaming /admin/run-all-stream (_spawn_detached) omits stdout/stderr
    PIPE arguments so the child inherits OS stdout/stderr and >256 KB of output
    cannot deadlock on an unread pipe buffer, while leaving the streaming path unchanged.
    """
    from pathlib import Path
    from app.routers import admin as admin_router

    done_marker = tmp_path / "detached_done.txt"
    heavy_child = tmp_path / "heavy_output_pipeline.py"
    heavy_child.write_text(
        "import pathlib, sys\n"
        "chunk = 'X' * 8192 + '\\n'\n"
        "for _ in range(40):  # >320 KB across stdout/stderr (> 64 KB pipe buffer)\n"
        "    sys.stdout.write(chunk)\n"
        "    sys.stdout.flush()\n"
        "    sys.stderr.write(chunk)\n"
        "    sys.stderr.flush()\n"
        f"pathlib.Path({str(done_marker)!r}).write_text('DONE')\n"
    )

    mini_app = FastAPI()
    mini_app.include_router(admin_router.router)

    captured_kwargs: list[dict] = []
    orig_create_subproc = asyncio.create_subprocess_exec

    async def _redirected_subproc(*args, **kwargs):
        captured_kwargs.append(dict(kwargs))
        new_args = list(args)
        if len(new_args) >= 2 and str(new_args[1]).endswith("run_pipeline.py"):
            new_args[1] = str(heavy_child)
        return await orig_create_subproc(*new_args, **kwargs)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _redirected_subproc)
    monkeypatch.setenv("ADMIN_SECRET_KEY", "test-secret")

    client = TestClient(mini_app)
    resp = client.post(
        "/admin/run-all-stream",
        headers={"X-Admin-Key": "test-secret", "Accept": "application/json"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "triggered"
    assert captured_kwargs == [{}]
    assert done_marker.read_text() == "DONE"
    out, err = capfd.readouterr()
    assert len(out) > 256 * 1024
    assert len(err) > 256 * 1024


