from datetime import date, timedelta
from unittest.mock import patch

from app.models import CategoryMetricDaily
from app.routers.dashboard import (
    _load_category_growth_metrics,
    _overview_cache_key_builder,
    get_overview,
)


def _add_cat_row(db_session, row_date: date, category: str, period_days: int, trend: float = 10.0, repo_count: int = 5):
    db_session.add(
        CategoryMetricDaily(
            date=row_date,
            category=category,
            period_days=period_days,
            total_stars=1000,
            total_contributors=50,
            total_merged_prs=20,
            weekly_velocity=15.0,
            mom_growth_pct=5.0,
            repo_count=repo_count,
            period_star_gain=100,
            period_pr_gain=10,
            avg_open_prs=3.0,
            trend_composite=trend,
        )
    )


def test_skips_partial_latest_date_and_picks_complete_date(db_session):
    today = date(2026, 12, 29)
    yesterday = today - timedelta(days=1)

    for i in range(6):
        _add_cat_row(db_session, yesterday, f"cat_{i}", period_days=7, trend=float(i + 1))

    # Sparse partial run on today (only 1 of 6 categories < 50%)
    _add_cat_row(db_session, today, "cat_0", period_days=7, trend=999.0)
    db_session.commit()

    result = _load_category_growth_metrics(db_session, period_days=7)
    assert len(result) == 6
    assert result[0].category == "cat_5"
    assert result[0].trend_composite == 6.0


def test_filters_max_date_by_requested_period_days(db_session):
    today = date(2026, 12, 29)
    yesterday = today - timedelta(days=1)

    # Newer date only exists for period_days=30
    _add_cat_row(db_session, today, "cat_a", period_days=30, trend=50.0)
    # Older date exists for period_days=7
    _add_cat_row(db_session, yesterday, "cat_b", period_days=7, trend=20.0)
    db_session.commit()

    res_7d = _load_category_growth_metrics(db_session, period_days=7)
    assert [c.category for c in res_7d] == ["cat_b"]

    res_30d = _load_category_growth_metrics(db_session, period_days=30)
    assert [c.category for c in res_30d] == ["cat_a"]


def test_falls_back_to_live_compute_when_no_cached_rows(db_session):
    fallback_row = {
        "category": "live_cat",
        "total_stars": 100,
        "total_contributors": 5,
        "total_merged_prs": 2,
        "weekly_velocity": 1.0,
        "mom_growth_pct": 0.0,
        "repo_count": 1,
        "period_star_gain": 10,
        "period_pr_gain": 1,
        "avg_open_prs": 0.5,
        "trend_composite": 42.0,
    }
    with patch("app.routers.dashboard.compute_category_growth", return_value=[fallback_row]) as mock_compute:
        result = _load_category_growth_metrics(db_session, period_days=90)
        mock_compute.assert_called_once_with(days=90, db=db_session)
        assert len(result) == 1
        assert result[0].category == "live_cat"


def test_overview_cache_key_includes_period_and_vertical():
    key_default = _overview_cache_key_builder(get_overview, namespace="dashboard", kwargs={})
    key_30d = _overview_cache_key_builder(
        get_overview, namespace="dashboard", kwargs={"period": "30d", "vertical": "ai"}
    )
    key_90d = _overview_cache_key_builder(
        get_overview, namespace="dashboard", kwargs={"period": "90d", "vertical": "ai"}
    )
    assert key_default == "dashboard:overview:7d:all"
    assert key_30d == "dashboard:overview:30d:ai"
    assert key_90d == "dashboard:overview:90d:ai"


def test_get_overview_passes_period_to_category_loader(db_session):
    today = date(2026, 12, 29)
    _add_cat_row(db_session, today, "cat_7d", period_days=7, trend=10.0)
    _add_cat_row(db_session, today, "cat_30d", period_days=30, trend=30.0)
    db_session.commit()

    overview_default = get_overview.__wrapped__(vertical=None, period="7d", db=db_session)
    assert [c.category for c in overview_default.category_growth] == ["cat_7d"]

    overview_30d = get_overview.__wrapped__(vertical=None, period="30d", db=db_session)
    assert [c.category for c in overview_30d.category_growth] == ["cat_30d"]


def test_cached_reads_ignore_rows_after_last_complete_snapshot(db_session):
    from datetime import datetime
    from app.models import DailyMetric, Repository

    for i in range(4):
        db_session.add(
            Repository(
                id=f"cr-{i}",
                owner="acme",
                name=f"repo-{i}",
                category="AI / ML",
                github_url=f"https://github.com/acme/repo-{i}",
                is_active=True,
            )
        )
    db_session.flush()

    complete_date = date(2026, 11, 9)
    partial_date = date(2026, 12, 29)
    for i in range(4):
        db_session.add(
            DailyMetric(
                id=f"dm-full-{i}",
                repo_id=f"cr-{i}",
                captured_at=datetime(2026, 11, 9, 12, 0, 0),
                stars=1000,
                merged_prs=50,
            )
        )
    db_session.add(
        DailyMetric(
            id="dm-partial-0",
            repo_id="cr-0",
            captured_at=datetime(2026, 12, 29, 8, 0, 0),
            stars=1100,
            merged_prs=55,
        )
    )

    _add_cat_row(db_session, complete_date, "complete_cat", period_days=7, trend=10.0)
    _add_cat_row(db_session, partial_date, "future_partial_cat", period_days=7, trend=99.0)
    db_session.commit()

    result = _load_category_growth_metrics(db_session, period_days=7)
    assert [c.category for c in result] == ["complete_cat"]

