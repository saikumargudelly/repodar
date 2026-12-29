"""Regression tests for dashboard period filter fixes (Stages 2–4)."""
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import DailyMetric, Repository
from app.routers.dashboard import _load_category_growth_metrics
from app.services.ingestion import compute_safe_metric_delta
from app.services.scoring import compute_category_growth


def _make_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_compute_safe_metric_delta_handles_failed_zero_and_recovery():
    # Normal initial good value: no prior baseline -> delta 0
    assert compute_safe_metric_delta(100, None) == (100, 0)
    # Normal increase
    assert compute_safe_metric_delta(125, 100) == (125, 25)
    # Failed fetch returning 0 after positive baseline -> keep last_good, delta 0
    assert compute_safe_metric_delta(0, 125) == (125, 0)
    # Missing fetch returning None after positive baseline -> keep last_good, delta 0
    assert compute_safe_metric_delta(None, 125) == (125, 0)
    # Next good value compares against last_good (125), NOT 0
    assert compute_safe_metric_delta(130, 125) == (130, 5)
    # Downward correction (still > 0) clamps delta at 0
    assert compute_safe_metric_delta(120, 130) == (120, 0)


def test_compute_category_growth_raises_on_db_error():
    db = _make_session()
    with patch.object(db, "query", side_effect=RuntimeError("db down")):
        with pytest.raises(RuntimeError, match="db down"):
            compute_category_growth(days=7, db=db)
    db.close()


def test_compute_category_growth_empty_db_returns_empty():
    db = _make_session()
    assert compute_category_growth(days=7, db=db) == []
    db.close()


def test_seeded_periods_return_distinct_known_answers_and_short_history():
    db = _make_session()
    repo = Repository(
        id="r1",
        owner="acme",
        name="ai-tool",
        category="AI / ML",
        github_url="https://github.com/acme/ai-tool",
        is_active=True,
    )
    db.add(repo)
    db.flush()

    base_day = datetime(2026, 6, 1, 12, 0, 0)
    # Seed 40 daily snapshots (day 0 .. day 39): +10 stars/day, +2 PRs/day
    for d in range(40):
        db.add(
            DailyMetric(
                id=f"m-{d}",
                repo_id="r1",
                captured_at=base_day + timedelta(days=d),
                stars=1000 + d * 10,
                merged_prs=200 + d * 2,
                daily_star_delta=10 if d > 0 else 0,
                daily_pr_delta=2 if d > 0 else 0,
                contributors=10,
                open_prs=5,
                open_issues=10,
                releases=1,
            )
        )
    db.commit()

    r1 = compute_category_growth(days=1, db=db)
    r7 = compute_category_growth(days=7, db=db)
    r30 = compute_category_growth(days=30, db=db)
    r90 = compute_category_growth(days=90, db=db)

    assert len(r1) == len(r7) == len(r30) == len(r90) == 1
    assert r1[0]["period_star_gain"] == 20   # day 39 (1390) - prior good day 37 (1370)
    assert r7[0]["period_star_gain"] == 80   # day 39 (1390) - prior good day 31 (1310)
    assert r30[0]["period_star_gain"] == 310 # day 39 (1390) - prior good day 8 (1080)
    assert r90[0]["period_star_gain"] == 390 # day 39 (1390) - day 0 (1000), no prior
    assert r1[0]["period_pr_gain"] < r7[0]["period_pr_gain"] < r30[0]["period_pr_gain"] < r90[0]["period_pr_gain"]
    # Short history metadata
    assert r90[0]["data_days_available"] == 39
    assert r90[0]["data_as_of"] == "2026-07-10"
    # No prior period for 90d -> mom_growth_pct is None
    assert r90[0]["mom_growth_pct"] is None
    # True weekly rate from exact start snapshot (day 31 -> 39 is 8d; day 8 -> 39 is 31d)
    assert r7[0]["weekly_velocity"] == 70.0
    assert r30[0]["weekly_velocity"] == 70.0

    # Consistent repo_count across ALL periods
    assert r1[0]["repo_count"] == r7[0]["repo_count"] == r30[0]["repo_count"] == r90[0]["repo_count"] == 1

    # Uncached period returns [] (no live full-history fallback on user request path)
    assert _load_category_growth_metrics(db, period_days=30) == []

    # After writing cache, loader path matches live path and preserves metadata
    from app.services.scoring import _write_category_metrics_cache
    _write_category_metrics_cache(db, days=30)
    db.commit()

    loaded = _load_category_growth_metrics(db, period_days=30)
    assert len(loaded) == 1
    assert loaded[0].period_star_gain == r30[0]["period_star_gain"]
    assert loaded[0].data_days_available == 39
    assert loaded[0].data_as_of == "2026-07-10"
    db.close()


def test_seven_day_gap_and_failed_fetch_totals():
    db = _make_session()
    repo = Repository(
        id="r-gap",
        owner="acme",
        name="gap-repo",
        category="AI / ML",
        categories=["AI / ML", "AI / ML"],  # duplicate category must deduplicate
        github_url="https://github.com/acme/gap-repo",
        is_active=True,
    )
    db.add(repo)
    db.flush()

    # Snapshot 1: day 0, good merged_prs=500
    db.add(
        DailyMetric(
            id="g-0",
            repo_id="r-gap",
            captured_at=datetime(2026, 6, 24, 12, 0, 0),
            stars=1000,
            merged_prs=500,
            daily_star_delta=0,
            daily_pr_delta=0,
            contributors=10,
            open_prs=5,
            open_issues=10,
            releases=1,
        )
    )
    # Snapshot 2: 7 days later, failed fetch saved merged_prs=0
    db.add(
        DailyMetric(
            id="g-1",
            repo_id="r-gap",
            captured_at=datetime(2026, 7, 1, 12, 0, 0),
            stars=1070,
            merged_prs=0,
            daily_star_delta=70,
            daily_pr_delta=0,
            contributors=10,
            open_prs=5,
            open_issues=10,
            releases=1,
        )
    )
    db.commit()

    # For 1d: only snapshot g-1 falls inside the window, but gain is measured from g-0 (7 days earlier)
    # so weekly_velocity divides 70 by 7.0 days = 70.0/wk (matching 7d!).
    r1 = compute_category_growth(days=1, db=db)
    assert r1[0]["weekly_velocity"] == 70.0
    assert r1[0]["mom_growth_pct"] is None
    # Single snapshot inside 1d window compares against earlier good snapshot g-0 (1070 - 1000 = 70)
    assert r1[0]["period_star_gain"] == 70
    # Totals use last good value (500, NOT 0) and deduplicated repo_count=1
    assert r1[0]["total_merged_prs"] == 500
    assert r1[0]["repo_count"] == 1

    # For 7d: both snapshots (7.0 days apart) are inside window -> weekly_velocity = 70/7*7 = 70.0
    r7 = compute_category_growth(days=7, db=db)
    assert r7[0]["weekly_velocity"] == 70.0
    assert r7[0]["total_merged_prs"] == 500
    assert r7[0]["repo_count"] == 1
    db.close()


def test_drop_then_recover_pr_and_negative_star_loss():
    db = _make_session()
    repo = Repository(
        id="r-drop",
        owner="acme",
        name="drop-recover",
        category="DevTools",
        github_url="https://github.com/acme/drop-recover",
        is_active=True,
    )
    db.add(repo)
    db.flush()

    snapshots = [
        (datetime(2026, 6, 1, 12, 0, 0), 1000, 100),  # prior good PR high = 100
        (datetime(2026, 6, 20, 12, 0, 0), 1000, 80),  # drop inside 30d window
        (datetime(2026, 6, 25, 12, 0, 0), 950, 95),   # partial recover (< 100) + star loss
        (datetime(2026, 6, 30, 12, 0, 0), 970, 115),  # rises above prior high (115 - 100 = 15)
    ]
    for i, (ts, stars, prs) in enumerate(snapshots):
        db.add(
            DailyMetric(
                id=f"dr-{i}",
                repo_id="r-drop",
                captured_at=ts,
                stars=stars,
                merged_prs=prs,
                daily_star_delta=0,
                daily_pr_delta=0,
                contributors=5,
                open_prs=2,
                open_issues=3,
                releases=1,
            )
        )
    db.commit()

    # Over 15d window (June 15..30): prior_max_good_pr = 100, win_max_good_pr = 115 -> gain = 15
    # Stars: win_last_good_stars (970) - win_first_good_stars (1000) = -30
    res = compute_category_growth(days=15, db=db)
    assert res[0]["period_pr_gain"] == 15
    assert res[0]["period_star_gain"] == -30

    # Over 7d window (June 23..30): prior_max_good_pr = 100, win_max_good_pr = 115 -> gain = 15
    # Stars: win_last_good_stars (970) - prior_last_good_stars (1000 on June 20) = -30
    res7 = compute_category_growth(days=7, db=db)
    assert res7[0]["period_pr_gain"] == 15
    assert res7[0]["period_star_gain"] == -30
    db.close()


def test_sparse_prior_window_returns_null_growth():
    db = _make_session()
    repo = Repository(
        id="r-sparse",
        owner="acme",
        name="sparse-prior",
        category="AI / ML",
        github_url="https://github.com/acme/sparse-prior",
        is_active=True,
    )
    db.add(repo)
    db.flush()

    # For 90d window (cutoff = Apr 2..Jul 1), prior window is Jan 2..Apr 2 (90d).
    # Only 13 days of prior data (Mar 4..17) < 50% coverage (45d) -> mom_growth_pct MUST be None.
    for ts, stars, delta in [
        (datetime(2026, 3, 4, 12, 0, 0), 1000, 100),
        (datetime(2026, 3, 17, 12, 0, 0), 1200, 200),
        (datetime(2026, 6, 1, 12, 0, 0), 1500, 300),
        (datetime(2026, 7, 1, 12, 0, 0), 2500, 1000),
    ]:
        db.add(
            DailyMetric(
                id=f"sp-{ts.date()}",
                repo_id="r-sparse",
                captured_at=ts,
                stars=stars,
                merged_prs=50,
                daily_star_delta=delta,
                daily_pr_delta=0,
                contributors=5,
                open_prs=2,
                open_issues=3,
                releases=1,
            )
        )
    db.commit()

    res90 = compute_category_growth(days=90, db=db)
    assert res90[0]["mom_growth_pct"] is None
    db.close()


def test_weekly_velocity_uses_same_start_snapshot_as_gain_30d_vs_90d():
    db = _make_session()
    repo = Repository(
        id="r-rate",
        owner="acme",
        name="same-start",
        category="AI / ML",
        github_url="https://github.com/acme/same-start",
        is_active=True,
    )
    db.add(repo)
    db.flush()

    # Shared starting snapshot on 2026-05-31 (1 day before 30d cutoff 2026-06-01, inside 90d cutoff 2026-04-02).
    for ts, stars in [
        (datetime(2026, 5, 31, 0, 0, 0), 1000),
        (datetime(2026, 6, 6, 0, 0, 0), 1000),
        (datetime(2026, 7, 1, 0, 0, 0), 1310),
    ]:
        db.add(
            DailyMetric(
                id=f"rt-{ts.date()}",
                repo_id="r-rate",
                captured_at=ts,
                stars=stars,
                merged_prs=10,
                daily_star_delta=0,
                daily_pr_delta=0,
                contributors=5,
                open_prs=1,
                open_issues=1,
                releases=1,
            )
        )
    db.commit()

    r30 = compute_category_growth(days=30, db=db)
    r90 = compute_category_growth(days=90, db=db)
    assert r30[0]["period_star_gain"] == r90[0]["period_star_gain"] == 310
    # Exact span from 2026-05-31 to 2026-07-01 is 31.0 days -> 310 / 31 * 7 = 70.0/wk in BOTH 30d and 90d
    assert r30[0]["weekly_velocity"] == r90[0]["weekly_velocity"] == 70.0
    db.close()


def test_skips_partial_latest_snapshot_day():
    db = _make_session()
    for i in range(6):
        db.add(
            Repository(
                id=f"rc-{i}",
                owner="acme",
                name=f"repo-{i}",
                category="AI / ML",
                github_url=f"https://github.com/acme/repo-{i}",
                is_active=True,
            )
        )
    db.flush()

    # Complete snapshot on 2026-11-09 (all 6 repos)
    for i in range(6):
        db.add(
            DailyMetric(
                id=f"full-{i}",
                repo_id=f"rc-{i}",
                captured_at=datetime(2026, 11, 9, 12, 0, 0),
                stars=1000 + i * 10,
                merged_prs=50,
                daily_star_delta=10,
                daily_pr_delta=1,
                contributors=5,
                open_prs=2,
                open_issues=3,
                releases=1,
            )
        )
    # Partial snapshot on 2026-12-29 (only 1 of 6 repos < 50% threshold)
    db.add(
        DailyMetric(
            id="partial-0",
            repo_id="rc-0",
            captured_at=datetime(2026, 12, 29, 8, 0, 0),
            stars=1500,
            merged_prs=60,
            daily_star_delta=500,
            daily_pr_delta=10,
            contributors=5,
            open_prs=2,
            open_issues=3,
            releases=1,
        )
    )
    db.commit()

    res = compute_category_growth(days=7, db=db)
    assert res[0]["data_as_of"] == "2026-11-09"
    # Totals must ignore the partial 2026-12-29 row (stars=1500, merged_prs=60)
    assert res[0]["total_stars"] == sum(1000 + i * 10 for i in range(6))
    assert res[0]["total_merged_prs"] == 300
    db.close()


def test_cache_write_and_read_with_partial_latest_day():
    from app.models import CategoryMetricDaily
    from app.services.scoring import _write_category_metrics_cache

    db = _make_session()
    for i in range(4):
        db.add(
            Repository(
                id=f"cw-{i}",
                owner="acme",
                name=f"repo-{i}",
                category="AI / ML",
                github_url=f"https://github.com/acme/repo-{i}",
                is_active=True,
            )
        )
    db.flush()

    for i in range(4):
        db.add(
            DailyMetric(
                id=f"cw-full-{i}",
                repo_id=f"cw-{i}",
                captured_at=datetime(2026, 11, 9, 12, 0, 0),
                stars=1000,
                merged_prs=50,
            )
        )
    db.add(
        DailyMetric(
            id="cw-partial-0",
            repo_id="cw-0",
            captured_at=datetime(2026, 12, 29, 8, 0, 0),
            stars=9999,
            merged_prs=999,
        )
    )
    db.commit()

    written = _write_category_metrics_cache(db, days=7)
    db.commit()
    assert written == 1

    cached_row = db.query(CategoryMetricDaily).filter_by(period_days=7).one()
    assert cached_row.date.isoformat() == "2026-11-09"
    assert cached_row.total_stars == 4000
    assert cached_row.total_merged_prs == 200

    loaded = _load_category_growth_metrics(db, period_days=7)
    assert len(loaded) == 1
    assert loaded[0].data_as_of == "2026-11-09"
    assert loaded[0].total_stars == 4000
    assert loaded[0].total_merged_prs == 200
    db.close()


def test_one_stale_repo_does_not_skew_category_rate():
    db = _make_session()
    for rid in ("fresh", "stale"):
        db.add(
            Repository(
                id=rid,
                owner="acme",
                name=rid,
                category="AI / ML",
                github_url=f"https://github.com/acme/{rid}",
                is_active=True,
            )
        )
    db.flush()

    # Fresh repo: 2026-10-10 (1000) -> 2026-11-09 (1300) = +300 in 30d = 70.0/wk
    db.add(DailyMetric(id="f1", repo_id="fresh", captured_at=datetime(2026, 10, 10, 0, 0, 0), stars=1000, merged_prs=10))
    db.add(DailyMetric(id="f2", repo_id="fresh", captured_at=datetime(2026, 11, 9, 0, 0, 0), stars=1300, merged_prs=10))
    # Stale repo: prior snapshot is 138 days old (2026-06-24, way beyond 7d limit) -> falls back to 2026-10-15..2026-11-09 (25d)
    db.add(DailyMetric(id="s0", repo_id="stale", captured_at=datetime(2026, 6, 24, 0, 0, 0), stars=5000, merged_prs=10))
    db.add(DailyMetric(id="s1", repo_id="stale", captured_at=datetime(2026, 10, 15, 0, 0, 0), stars=4750, merged_prs=10))
    db.add(DailyMetric(id="s2", repo_id="stale", captured_at=datetime(2026, 11, 9, 0, 0, 0), stars=4750, merged_prs=10))
    db.commit()

    res = compute_category_growth(days=30, db=db)
    # Stale repo gain is 0 (4750 - 4750), NOT -250 (4750 - 5000), and rate stays 70.0/wk!
    assert res[0]["period_star_gain"] == 300
    assert res[0]["weekly_velocity"] == 70.0
    db.close()


def test_last_complete_snapshot_holds_after_35_partial_days():
    db = _make_session()
    for i in range(4):
        db.add(
            Repository(
                id=f"p35-{i}",
                owner="acme",
                name=f"p35-{i}",
                category="AI / ML",
                github_url=f"https://github.com/acme/p35-{i}",
                is_active=True,
            )
        )
    db.flush()

    # Complete snapshot on 2026-11-01 (all 4 repos)
    for i in range(4):
        db.add(
            DailyMetric(
                id=f"p35-full-{i}",
                repo_id=f"p35-{i}",
                captured_at=datetime(2026, 11, 1, 12, 0, 0),
                stars=1000,
                merged_prs=20,
            )
        )
    # 35 consecutive partial days (only 1 of 4 repos each day)
    for d in range(1, 36):
        db.add(
            DailyMetric(
                id=f"p35-part-{d}",
                repo_id="p35-0",
                captured_at=datetime(2026, 11, 1, 12, 0, 0) + timedelta(days=d),
                stars=1000 + d,
                merged_prs=20 + d,
            )
        )
    db.commit()

    res = compute_category_growth(days=7, db=db)
    assert res[0]["data_as_of"] == "2026-11-01"
    db.close()
