import asyncio
import uuid
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import event

from app.models import ComputedMetric, DailyMetric, RepoRelease, Repository
from app.routers.dashboard import get_breakout_radar, get_overview


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _make_repo(
    session,
    *,
    owner: str,
    name: str,
    category: str = "Agent Frameworks",
    stars_snapshot: int = 0,
    age_days: int = 0,
    github_created_at: datetime | None = None,
    created_at: datetime | None = None,
    primary_language: str | None = "Python",
    description: str | None = "Flagship test repository",
    last_fetched_at: datetime | None = None,
) -> Repository:
    repo = Repository(
        id=str(uuid.uuid4()),
        owner=owner,
        name=name,
        category=category,
        github_url=f"https://github.com/{owner}/{name}",
        description=description,
        primary_language=primary_language,
        age_days=age_days,
        github_created_at=github_created_at,
        created_at=created_at or _utcnow_naive(),
        last_fetched_at=last_fetched_at,
        is_active=True,
        source="auto_discovered",
        stars_snapshot=stars_snapshot,
    )
    session.add(repo)
    session.flush()
    return repo


def _add_computed_metric(
    session,
    *,
    repo_id: str,
    scored_date: date,
    computed_at: datetime | None = None,
    trend_score: float = 0.5,
    acceleration: float = 12.0,
    vel7: float = 80.0,
    vel30: float = 30.0,
    sustainability_score: float = 0.72,
    sustainability_label: str = "GREEN",
) -> None:
    session.add(
        ComputedMetric(
            repo_id=repo_id,
            date=scored_date,
            computed_at=computed_at or _utcnow_naive(),
            trend_score=trend_score,
            acceleration=acceleration,
            star_velocity_7d=vel7,
            star_velocity_30d=vel30,
            contributor_growth_rate=0.25,
            sustainability_score=sustainability_score,
            sustainability_label=sustainability_label,
        )
    )


def _add_daily_series(
    session,
    *,
    repo_id: str,
    stars: list[int],
    language_breakdown: dict | None = None,
    end_dt: datetime | None = None,
) -> None:
    anchor = end_dt or _utcnow_naive()
    start = anchor - timedelta(days=len(stars) - 1)
    for idx, star_count in enumerate(stars):
        session.add(
            DailyMetric(
                id=str(uuid.uuid4()),
                repo_id=repo_id,
                captured_at=start + timedelta(days=idx),
                stars=star_count,
                daily_star_delta=star_count - stars[idx - 1] if idx > 0 else 0,
                language_breakdown=language_breakdown if idx == len(stars) - 1 else None,
            )
        )


def test_radar_age_uses_github_created_at_never_db_created_at_and_returns_null_when_missing(db_session):
    now = _utcnow_naive()
    scored_date = date.today()

    # Repo 1: DB row inserted today, but true GitHub creation was 400 days ago.
    established = _make_repo(
        db_session,
        owner="vercel-labs",
        name="agent-browser",
        stars_snapshot=12000,
        age_days=0,  # stale 0d on column
        github_created_at=now - timedelta(days=400),
        created_at=now,
    )
    # Repo 2: No GitHub creation timestamp and age_days=0 -> must return age_days=None (never 0d).
    unknown_age = _make_repo(
        db_session,
        owner="qodo-ai",
        name="pr-agent",
        stars_snapshot=6500,
        age_days=0,
        github_created_at=None,
        created_at=now - timedelta(days=2),
    )

    for repo in (established, unknown_age):
        _add_computed_metric(db_session, repo_id=repo.id, scored_date=scored_date, trend_score=0.6)
    db_session.commit()

    results = asyncio.run(get_breakout_radar(stage="all", limit=20, db=db_session))
    by_slug = {f"{r.owner}/{r.name}": r for r in results}

    assert by_slug["vercel-labs/agent-browser"].age_days in (399, 400, 401)
    assert by_slug["qodo-ai/pr-agent"].age_days is None


def test_radar_excludes_zero_stars_and_falls_back_to_latest_daily_metric(db_session):
    scored_date = date.today()

    # Unsynced repo with 0 snapshot and 0 daily_metrics -> MUST be excluded.
    unsynced = _make_repo(
        db_session,
        owner="max-sixty",
        name="worktrunk",
        stars_snapshot=0,
        age_days=0,
    )
    # Snapshot is 0, but DailyMetric has 820 stars -> MUST be included via fallback as Early Gem!
    fallback_early = _make_repo(
        db_session,
        owner="acme",
        name="fast-agent",
        stars_snapshot=0,
        age_days=45,
        primary_language=None,
    )
    _add_computed_metric(db_session, repo_id=unsynced.id, scored_date=scored_date, trend_score=0.95, vel7=200.0)
    _add_computed_metric(db_session, repo_id=fallback_early.id, scored_date=scored_date, trend_score=0.7, vel7=120.0)
    _add_daily_series(
        db_session,
        repo_id=fallback_early.id,
        stars=[500, 560, 620, 690, 750, 820],
        language_breakdown={"Rust": 88.5, "Shell": 11.5},
    )
    db_session.commit()

    early_rows = asyncio.run(get_breakout_radar(stage="early", limit=20, db=db_session))
    breakout_rows = asyncio.run(get_breakout_radar(stage="breakout", limit=20, db=db_session))

    assert all(r.stars > 0 for r in early_rows)
    assert all(r.stars > 0 for r in breakout_rows)
    assert all(f"{r.owner}/{r.name}" != "max-sixty/worktrunk" for r in breakout_rows)

    assert len(early_rows) == 1
    hit = early_rows[0]
    assert hit.owner == "acme"
    assert hit.name == "fast-agent"
    assert hit.stars == 820
    assert hit.primary_language == "Rust"
    assert hit.sparkline == [500, 560, 620, 690, 750, 820]
    assert hit.sustainability_status == "Healthy"
    assert hit.description == "Flagship test repository"


def test_radar_batches_sparkline_in_single_query_no_n_plus_one(engine, db_session):
    scored_date = date.today()
    for i in range(12):
        repo = _make_repo(
            db_session,
            owner=f"org{i}",
            name=f"repo{i}",
            stars_snapshot=1500 + i * 100,
            age_days=30 + i,
        )
        _add_computed_metric(
            db_session,
            repo_id=repo.id,
            scored_date=scored_date,
            trend_score=0.5 + i * 0.01,
            vel7=40.0 + i,
        )
        _add_daily_series(
            db_session,
            repo_id=repo.id,
            stars=[1000 + d * 20 for d in range(10)],
        )
    db_session.commit()

    sql_statements: list[str] = []

    def _capture_sql(conn, cursor, statement, parameters, context, executemany):
        sql_statements.append(statement)

    event.listen(engine, "before_cursor_execute", _capture_sql)
    try:
        rows = asyncio.run(get_breakout_radar(stage="breakout", sort_by="breakout_score", limit=12, db=db_session))
    finally:
        event.remove(engine, "before_cursor_execute", _capture_sql)

    assert len(rows) == 12
    assert all(len(r.sparkline) == 10 for r in rows)
    # Constant number of batched queries regardless of repo count (zero N+1).
    assert len(sql_statements) <= 8


def test_overview_as_of_uses_actual_latest_ingestion_timestamp(db_session):
    old_scored_date = date(2026, 12, 4)
    recent_capture = datetime(2026, 12, 14, 5, 10, 0)

    repo = _make_repo(
        db_session,
        owner="fresh",
        name="telemetry",
        stars_snapshot=2500,
        age_days=90,
        last_fetched_at=recent_capture,
    )
    _add_computed_metric(
        db_session,
        repo_id=repo.id,
        scored_date=old_scored_date,
        computed_at=datetime(2026, 12, 4, 2, 0, 0),
    )
    _add_daily_series(
        db_session,
        repo_id=repo.id,
        stars=[2400, 2500],
        end_dt=recent_capture,
    )
    db_session.commit()

    from fastapi_cache import FastAPICache

    asyncio.run(FastAPICache.clear(namespace="dashboard"))
    resp = asyncio.run(get_overview(vertical=None, db=db_session))
    assert resp.as_of == "2026-12-14T05:10:00Z"


def test_radar_daily_deltas_accel_ratio_percentile_and_zero_division_safety(db_session):
    now = _utcnow_naive()
    scored_date = date.today()

    # Repo 1: 7 days with prior 4 days = 0 (tests zero-division safety!) and last 3 days = 30/d
    repo_zero_prior = _make_repo(
        db_session,
        owner="zero",
        name="prior",
        stars_snapshot=500,
        age_days=30,
    )
    # Repo 2: steady 10/d prior 4 days, 40/d last 3 days -> 4.0x acceleration_ratio
    repo_accel = _make_repo(
        db_session,
        owner="fast",
        name="accel",
        stars_snapshot=800,
        age_days=45,
    )
    _add_computed_metric(db_session, repo_id=repo_zero_prior.id, scored_date=scored_date, trend_score=0.4, vel7=12.0, acceleration=10.0)
    _add_computed_metric(db_session, repo_id=repo_accel.id, scored_date=scored_date, trend_score=0.8, vel7=25.0, acceleration=30.0)

    # 7 daily_metrics for repo_zero_prior: prior 4 deltas = 0, last 3 deltas = 30
    for idx, delta in enumerate([0, 0, 0, 0, 30, 30, 30]):
        db_session.add(
            DailyMetric(
                id=str(uuid.uuid4()),
                repo_id=repo_zero_prior.id,
                captured_at=now - timedelta(days=6 - idx),
                stars=410 + idx * delta,
                daily_star_delta=delta,
                contributors=5 + idx,
            )
        )

    # 7 daily_metrics for repo_accel: prior 4 deltas = 10, last 3 deltas = 40
    for idx, delta in enumerate([10, 10, 10, 10, 40, 40, 40]):
        db_session.add(
            DailyMetric(
                id=str(uuid.uuid4()),
                repo_id=repo_accel.id,
                captured_at=now - timedelta(days=6 - idx),
                stars=640 + idx * 20,
                daily_star_delta=delta,
                contributors=10 + idx,
            )
        )

    db_session.add(
        RepoRelease(
            id=str(uuid.uuid4()),
            repo_id=repo_accel.id,
            tag_name="v0.4.2",
            published_at=now - timedelta(days=3),
        )
    )
    db_session.commit()

    rows = asyncio.run(get_breakout_radar(stage="early", limit=20, db=db_session))
    by_slug = {f"{r.owner}/{r.name}": r for r in rows}

    r_zero = by_slug["zero/prior"]
    assert r_zero.daily_deltas == [0, 0, 0, 0, 30, 30, 30]
    assert r_zero.acceleration_ratio == 30.0  # avg(30,30,30)=30 / max(0, 1.0)=1.0
    assert r_zero.new_contributors_7d == 6
    assert r_zero.trending_median_velocity is None
    assert r_zero.updated_at is not None

    r_accel = by_slug["fast/accel"]
    assert r_accel.daily_deltas == [10, 10, 10, 10, 40, 40, 40]
    assert r_accel.acceleration_ratio == 4.0
    assert r_accel.latest_release_tag == "v0.4.2"
    assert r_accel.latest_release_days_ago in (2, 3, 4)
    assert r_accel.breakout_percentile == 100
    assert r_zero.breakout_percentile == 0
