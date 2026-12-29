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


def test_returns_empty_without_live_compute_when_no_cached_rows(db_session):
    with patch("app.services.scoring.compute_category_growth") as mock_compute:
        result = _load_category_growth_metrics(db_session, period_days=90)
        mock_compute.assert_not_called()
        assert result == []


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

    for i in range(4):
        _add_cat_row(db_session, complete_date, f"complete_cat_{i}", period_days=7, trend=10.0 + i, repo_count=5)
    _add_cat_row(db_session, partial_date, "future_partial_cat", period_days=7, trend=99.0, repo_count=1)
    db_session.commit()

    result = _load_category_growth_metrics(db_session, period_days=7)
    assert [c.category for c in result] == [f"complete_cat_{i}" for i in range(3, -1, -1)]


def test_skips_partial_rows_after_last_complete_day_without_daily_metrics_scan(db_session):
    """Cached reads must reject partial rows after the last complete day (low cat_count,
    low repo_sum even with >=50% categories, and >7 consecutive partial days) without
    scanning daily_metrics."""
    complete_date = date(2026, 11, 9)
    for i in range(28):
        _add_cat_row(
            db_session,
            complete_date,
            f"cat_{i:02d}",
            period_days=7,
            trend=float(i + 1),
            repo_count=100,
        )

    # 8 consecutive sparse partial days (beyond the old .limit(7) window)
    for offset in range(1, 9):
        partial_day = complete_date + timedelta(days=offset)
        for j in range(3):
            _add_cat_row(
                db_session,
                partial_day,
                f"cat_{j:02d}",
                period_days=7,
                trend=999.0,
                repo_count=1,
            )

    # Partial day with >=50% of categories (20/28) but tiny repo_count sum (20 vs 2800)
    many_cats_partial_day = date(2026, 12, 29)
    for j in range(20):
        _add_cat_row(
            db_session,
            many_cats_partial_day,
            f"cat_{j:02d}",
            period_days=7,
            trend=888.0,
            repo_count=1,
        )
    db_session.commit()

    from sqlalchemy import event

    executed_sql: list[str] = []

    def _capture_sql(conn, cursor, statement, parameters, context, executemany):
        executed_sql.append(statement.lower())

    bind = db_session.get_bind()
    event.listen(bind, "before_cursor_execute", _capture_sql)
    try:
        result = _load_category_growth_metrics(db_session, period_days=7)
    finally:
        event.remove(bind, "before_cursor_execute", _capture_sql)

    assert len(result) == 28
    assert all(c.data_as_of == "2026-11-09" for c in result)
    assert result[0].category == "cat_27"
    assert result[0].trend_composite == 28.0
    assert not any(
        "daily_metrics" in sql and "group by" in sql
        for sql in executed_sql
    ), f"Unexpected full-history daily_metrics GROUP BY scan: {executed_sql}"


def test_overview_and_reports_cache_status_hit_and_miss(db_session):
    from app.models.ecosystem_report import EcosystemReport
    from app.routers.dashboard import _load_category_growth_with_status
    from app.routers.reports import get_monthly_report, get_weekly_report

    # Miss path: empty category_metrics_daily
    rows, status = _load_category_growth_with_status(db_session, period_days=7)
    assert rows == []
    assert status == "miss"

    overview_miss = get_overview.__wrapped__(vertical=None, period="7d", db=db_session)
    assert overview_miss.category_cache_status == "miss"
    assert overview_miss.category_growth == []

    with patch("app.routers.reports._generate_strategic_insight") as mock_insight:
        weekly_miss = get_weekly_report(db=db_session)
        mock_insight.assert_not_called()
    assert weekly_miss.category_cache_status == "miss"
    assert weekly_miss.category_momentum == []
    assert "being prepared" in weekly_miss.strategic_insight.lower()

    monthly_miss = get_monthly_report(db=db_session)
    assert monthly_miss.category_cache_status == "miss"
    assert monthly_miss.category_dominance == []
    assert "AI Infrastructure" not in monthly_miss.macro_summary
    assert "Unknown" not in monthly_miss.macro_summary
    assert "being prepared" in monthly_miss.macro_summary.lower()
    assert "being prepared" in monthly_miss.adoption_patterns.lower()
    assert "being prepared" in monthly_miss.infra_layer_shifts.lower()
    assert db_session.query(EcosystemReport).count() == 0

    # Hit path: populated category_metrics_daily
    _add_cat_row(db_session, date(2026, 11, 9), "AI / ML", period_days=7, trend=25.0)
    db_session.commit()

    rows_hit, status_hit = _load_category_growth_with_status(db_session, period_days=7)
    assert len(rows_hit) == 1
    assert status_hit == "hit"

    overview_hit = get_overview.__wrapped__(vertical=None, period="7d", db=db_session)
    assert overview_hit.category_cache_status == "hit"
    assert [c.category for c in overview_hit.category_growth] == ["AI / ML"]

    with patch("app.routers.reports._generate_strategic_insight", return_value="insight") as mock_insight:
        weekly_hit = get_weekly_report(db=db_session)
        mock_insight.assert_called_once()
    assert weekly_hit.category_cache_status == "hit"
    assert [c.category for c in weekly_hit.category_momentum] == ["AI / ML"]

    monthly_hit = get_monthly_report(db=db_session)
    assert monthly_hit.category_cache_status == "hit"
    assert [c["category"] for c in monthly_hit.category_dominance] == ["AI / ML"]
    assert "AI / ML" in monthly_hit.macro_summary

