import json
import logging
import math
import asyncio
import threading
import time as _time
from enum import Enum
from typing import Callable, List, Optional
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, HTTPException, Request, Response
from sqlalchemy.orm import Session
from sqlalchemy import func, or_, String, case, select, text
from pydantic import BaseModel, Field
from fastapi_cache.decorator import cache

from app.database import get_db
from app.models import Repository, DailyMetric, ComputedMetric, TrendAlert, CategoryMetricDaily, RepoRelease
from app.routers.admin import require_admin_key
from app.services.scoring import compute_category_growth
from app.services.radar_constants import (
    DEFAULT_VELOCITY_FLOOR,
    EARLY_VELOCITY_FLOOR,
    compute_trailing_3d_vel_series,
    compute_winsorized_scores,
    evaluate_sustained_and_spike,
    normalize_vertical,
    resolve_vertical_categories,
    vertical_filter_clause,
)




logger = logging.getLogger(__name__)
_TELEMETRY_META_TTL_S = 60.0
_telemetry_meta_lock = threading.Lock()
_telemetry_meta_cache: dict[int, tuple[float, date, Optional[datetime], Optional[str]]] = {}


def clear_telemetry_caches() -> None:
    """Clear in-process telemetry metadata cache (called after pipeline sync)."""
    with _telemetry_meta_lock:
        _telemetry_meta_cache.clear()
    with _last_complete_lock:
        _last_complete_cache.clear()


def _is_ephemeral_sqlite(db: Session) -> bool:
    try:
        bind = db.get_bind()
        if bind is None:
            return True
        return bind.dialect.name == "sqlite" and bind.url.database in (None, "", ":memory:")
    except Exception:
        return True


def _fetch_telemetry_meta(db: Session) -> tuple[date, Optional[datetime], Optional[str]]:
    """
    Fetch (latest_scored_date, max_dm_captured_at, as_of_iso_or_none) in ONE
    indexed SQL round-trip using ORDER BY ... DESC LIMIT 1 scalar subqueries,
    cached in-process for 60s on persistent databases.
    """
    use_cache = not _is_ephemeral_sqlite(db)
    cache_key = id(db.get_bind()) if use_cache else 0
    if use_cache:
        now_mono = _time.monotonic()
        with _telemetry_meta_lock:
            cached = _telemetry_meta_cache.get(cache_key)
            if cached and (now_mono - cached[0]) < _TELEMETRY_META_TTL_S:
                return cached[1], cached[2], cached[3]

    dm_q = db.query(DailyMetric.captured_at).order_by(DailyMetric.captured_at.desc()).limit(1).scalar_subquery()
    cm_q = db.query(ComputedMetric.computed_at).order_by(ComputedMetric.computed_at.desc()).limit(1).scalar_subquery()
    cat_q = db.query(CategoryMetricDaily.computed_at).order_by(CategoryMetricDaily.computed_at.desc()).limit(1).scalar_subquery()
    repo_q = (
        db.query(Repository.last_fetched_at)
        .filter(Repository.last_fetched_at.isnot(None))
        .order_by(Repository.last_fetched_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    cm_date_q = db.query(ComputedMetric.date).order_by(ComputedMetric.date.desc()).limit(1).scalar_subquery()

    row = db.query(dm_q, cm_q, cat_q, repo_q, cm_date_q).first()
    dm_dt, cm_dt, cat_dt, repo_dt, scored_date_val = row if row else (None, None, None, None, None)

    latest_date = scored_date_val if scored_date_val else date.today()
    max_dm_dt = _to_utc_naive(dm_dt)
    candidates = [norm for raw_dt in (dm_dt, cm_dt, cat_dt, repo_dt) if (norm := _to_utc_naive(raw_dt)) is not None]
    as_of_iso = max(candidates).strftime("%Y-%m-%dT%H:%M:%SZ") if candidates else None

    if use_cache:
        with _telemetry_meta_lock:
            _telemetry_meta_cache[cache_key] = (_time.monotonic(), latest_date, max_dm_dt, as_of_iso)

    return latest_date, max_dm_dt, as_of_iso


def _latest_scored_date(db: Session) -> date:
    """Return the most recent date that has computed_metrics rows, falling back to today."""
    return _fetch_telemetry_meta(db)[0]

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])

# RepoDar targets Python 3.11+ (see README), so built-in generics like
# list[str], dict[str, T], and tuple[...] are import-safe here.


def _parse_topics(topics_raw: Optional[str]) -> list[str]:
    if not topics_raw:
        return []
    try:
        parsed = json.loads(topics_raw)
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    return [str(topic) for topic in parsed if isinstance(topic, str) and topic.strip()]


def _repo_key(owner: str, name: str) -> str:
    return f"{owner.strip().lower()}/{name.strip().lower()}"


def _to_utc_naive(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _latest_telemetry_timestamp(db: Session, fallback_date: Optional[date] = None) -> str:
    """Return the latest actual ingestion/scoring/category timestamp across telemetry tables."""
    latest_date, _, as_of_iso = _fetch_telemetry_meta(db)
    if as_of_iso is not None:
        return as_of_iso
    return (fallback_date or latest_date).isoformat()


def _compute_effective_age_days(
    github_created_at: Optional[datetime],
    stored_age_days: Optional[int],
    last_fetched_at: Optional[datetime],
    now_utc: datetime,
) -> Optional[int]:
    """
    Compute repository age strictly from GitHub's creation timestamp (never DB row insertion time).
    Returns None when creation metadata is unavailable so UI renders '—' instead of '0d'.
    """
    gh_dt = _to_utc_naive(github_created_at)
    if gh_dt is not None:
        return max((now_utc - gh_dt).days, 0)
    if stored_age_days is not None and stored_age_days > 0:
        lf_dt = _to_utc_naive(last_fetched_at)
        elapsed = max((now_utc - lf_dt).days, 0) if lf_dt is not None else 0
        return stored_age_days + elapsed
    return None


def _sustainability_status(label: Optional[str]) -> str:
    key = (label or "").strip().upper()
    if key in ("GREEN", "HEALTHY", "ANBU"):
        return "Healthy"
    if key in ("RED", "CRITICAL", "LOW"):
        return "Critical"
    return "Caution"


def _extract_primary_language(primary_language: Optional[str], language_breakdown: Optional[object]) -> Optional[str]:
    if primary_language and primary_language.strip():
        return primary_language.strip()
    if not language_breakdown:
        return None
    parsed = language_breakdown
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except Exception:
            return None
    if isinstance(parsed, dict) and parsed:
        try:
            return max(parsed.items(), key=lambda item: float(item[1] or 0))[0]
        except Exception:
            return next(iter(parsed.keys()), None)
    return None


def _latest_daily_captured_subquery(db: Session, repo_ids: Optional[list[str]] = None):
    """Subquery yielding (repo_id, max_captured_at) for DailyMetric rows."""
    q = db.query(
        DailyMetric.repo_id.label("repo_id"),
        func.max(DailyMetric.captured_at).label("max_captured_at"),
    )
    if repo_ids is not None:
        q = q.filter(DailyMetric.repo_id.in_(repo_ids))
    return q.group_by(DailyMetric.repo_id).subquery()


def _latest_daily_stars_subquery(db: Session):
    """Latest DailyMetric.stars per repo_id for fallback when stars_snapshot is 0/null."""
    latest_dm_dates = _latest_daily_captured_subquery(db)
    return (
        db.query(
            DailyMetric.repo_id.label("repo_id"),
            func.max(DailyMetric.stars).label("latest_stars"),
        )
        .join(
            latest_dm_dates,
            (DailyMetric.repo_id == latest_dm_dates.c.repo_id)
            & (DailyMetric.captured_at == latest_dm_dates.c.max_captured_at),
        )
        .group_by(DailyMetric.repo_id)
        .subquery()
    )


def _effective_stars_expr(latest_dm_subq):
    """Prefer Repository.stars_snapshot when positive, falling back to latest DailyMetric.stars."""
    return case(
        (func.coalesce(Repository.stars_snapshot, 0) > 0, Repository.stars_snapshot),
        else_=func.coalesce(latest_dm_subq.c.latest_stars, 0),
    )


def _correlated_effective_stars_expr(db: Session):
    """
    Prefer Repository.stars_snapshot when positive; only execute the correlated
    indexed DailyMetric lookup when stars_snapshot <= 0 (short-circuited by CASE).
    """
    latest_dm_stars_correl = (
        db.query(DailyMetric.stars)
        .filter(DailyMetric.repo_id == Repository.id)
        .order_by(DailyMetric.captured_at.desc())
        .limit(1)
        .correlate(Repository)
        .scalar_subquery()
    )
    return case(
        (func.coalesce(Repository.stars_snapshot, 0) > 0, Repository.stars_snapshot),
        else_=func.coalesce(latest_dm_stars_correl, 0),
    )


def _summarize_daily_points(
    raw_points: list[tuple[object, int, int, Optional[int]]],
) -> tuple[list[tuple], list[int], Optional[int]]:
    """
    Compute (series_newest_first, daily_deltas_7d, new_contributors_7d) from
    newest-first (captured_at, stars, daily_star_delta, contributors) tuples.
    """
    series: list[tuple] = []
    deltas_raw: list[tuple[int, int]] = []
    contribs: list[int] = []
    for captured_at, stars_val, delta_val, contrib_val in raw_points:
        stars_int = int(stars_val or 0)
        series.append((captured_at, stars_int))
        deltas_raw.append((stars_int, int(delta_val or 0)))
        if contrib_val is not None:
            contribs.append(int(contrib_val))

    chrono = list(reversed(deltas_raw))[-7:]
    deltas: list[int] = []
    for idx, (s_val, d_val) in enumerate(chrono):
        if d_val > 0:
            deltas.append(d_val)
        elif idx > 0 and s_val > chrono[idx - 1][0]:
            deltas.append(s_val - chrono[idx - 1][0])
        else:
            deltas.append(0)
    if len(deltas) < 7:
        deltas = ([0] * (7 - len(deltas))) + deltas

    window_c = contribs[:7]
    new_contrib = max(window_c[0] - window_c[-1], 0) if len(window_c) >= 2 else None
    return series, deltas, new_contrib


def _fetch_batched_daily_telemetry(
    db: Session,
    repo_ids: list[str],
    points: int = 14,
    cutoff_dt: Optional[datetime] = None,
) -> tuple[dict[str, list[tuple]], dict[str, str], dict[str, list[int]], dict[str, Optional[int]]]:
    """
    Fetch up to `points` most recent DailyMetric rows per repo_id in ONE batched query
    (bounded by repo_id IN (...) and captured_at >= cutoff_dt), avoiding any N+1 queries.
    """
    from collections import defaultdict

    if not repo_ids:
        return {}, {}, {}, {}

    rn = func.row_number().over(
        partition_by=DailyMetric.repo_id,
        order_by=DailyMetric.captured_at.desc(),
    ).label("rn")

    base_dm = (
        db.query(
            DailyMetric.repo_id.label("repo_id"),
            DailyMetric.captured_at.label("captured_at"),
            DailyMetric.stars.label("stars"),
            DailyMetric.daily_star_delta.label("daily_star_delta"),
            DailyMetric.contributors.label("contributors"),
            DailyMetric.language_breakdown.label("language_breakdown"),
            rn,
        )
        .filter(DailyMetric.repo_id.in_(repo_ids))
    )
    if cutoff_dt is not None:
        base_dm = base_dm.filter(DailyMetric.captured_at >= cutoff_dt)
    ranked_subq = base_dm.subquery()

    rows = (
        db.query(
            ranked_subq.c.repo_id,
            ranked_subq.c.captured_at,
            ranked_subq.c.stars,
            ranked_subq.c.daily_star_delta,
            ranked_subq.c.contributors,
            ranked_subq.c.language_breakdown,
        )
        .filter(ranked_subq.c.rn <= points)
        .order_by(ranked_subq.c.repo_id.asc(), ranked_subq.c.captured_at.desc())
        .all()
    )

    raw_by_repo: dict[str, list[tuple[object, int, int, Optional[int]]]] = defaultdict(list)
    fallback_lang: dict[str, str] = {}
    for repo_id, captured_at, stars_val, delta_val, contrib_val, lang_breakdown in rows:
        raw_by_repo[repo_id].append((captured_at, int(stars_val or 0), int(delta_val or 0), contrib_val))
        if repo_id not in fallback_lang:
            extracted = _extract_primary_language(None, lang_breakdown)
            if extracted:
                fallback_lang[repo_id] = extracted

    series_by_repo: dict[str, list[tuple]] = {}
    daily_deltas_by_repo: dict[str, list[int]] = {}
    new_contributors_7d: dict[str, Optional[int]] = {}
    for repo_id, raw_pts in raw_by_repo.items():
        series, deltas, new_contrib = _summarize_daily_points(raw_pts)
        series_by_repo[repo_id] = series
        daily_deltas_by_repo[repo_id] = deltas
        new_contributors_7d[repo_id] = new_contrib

    return series_by_repo, fallback_lang, daily_deltas_by_repo, new_contributors_7d


def _fetch_batched_latest_releases(
    db: Session,
    repo_ids: list[str],
    now_utc: datetime,
) -> dict[str, tuple[str, int]]:
    """Fetch latest RepoRelease (tag_name, days_ago) per repo_id in ONE batched query."""
    if not repo_ids:
        return {}
    rn = func.row_number().over(
        partition_by=RepoRelease.repo_id,
        order_by=RepoRelease.published_at.desc(),
    ).label("rn")
    ranked = (
        db.query(
            RepoRelease.repo_id.label("repo_id"),
            RepoRelease.tag_name.label("tag_name"),
            RepoRelease.published_at.label("published_at"),
            rn,
        )
        .filter(RepoRelease.repo_id.in_(repo_ids))
        .subquery()
    )
    rows = (
        db.query(ranked.c.repo_id, ranked.c.tag_name, ranked.c.published_at)
        .filter(ranked.c.rn == 1)
        .all()
    )
    out: dict[str, tuple[str, int]] = {}
    for repo_id, tag_name, published_at in rows:
        pub_dt = _to_utc_naive(published_at)
        days_ago = max((now_utc - pub_dt).days, 0) if pub_dt is not None else 0
        out[repo_id] = (tag_name, days_ago)
    return out


def _latest_metric_subquery(db: Session, scored_date: date):
    """
    Returns the ComputedMetric rows for the specified scored_date.
    Since active repositories are scored in sync, filtering directly by date
    replaces the expensive row_number() partition window function, bypassing
    full history scans and resulting in a ~6x database speedup.
    """
    return (
        db.query(
            ComputedMetric.repo_id.label("repo_id"),
            ComputedMetric.trend_score.label("trend_score"),
            ComputedMetric.acceleration.label("acceleration"),
            ComputedMetric.star_velocity_7d.label("star_velocity_7d"),
            ComputedMetric.star_velocity_30d.label("star_velocity_30d"),
            ComputedMetric.contributor_growth_rate.label("contributor_growth_rate"),
            ComputedMetric.sustainability_score.label("sustainability_score"),
            ComputedMetric.sustainability_label.label("sustainability_label"),
        )
        .filter(ComputedMetric.date == scored_date)
        .subquery()
    )



# ─── Schemas ─────────────────────────────────────────────────────────────────

class BreakoutRepo(BaseModel):
    repo_id: str
    owner: str
    name: str
    category: str
    categories: Optional[List[str]] = None
    github_url: str
    trend_score: float
    acceleration: float
    star_velocity_7d: float
    sustainability_label: str
    age_days: int
    primary_language: Optional[str]


class SustainabilityEntry(BaseModel):
    repo_id: str
    owner: str
    name: str
    category: str
    sustainability_score: float
    sustainability_label: str
    trend_score: float


class CategoryMetrics(BaseModel):
    category: str
    total_stars: int
    total_contributors: int = 0
    total_merged_prs: int = 0
    weekly_velocity: Optional[float] = None
    mom_growth_pct: Optional[float] = None
    repo_count: int
    period_star_gain: int = 0
    period_pr_gain: int = 0
    avg_open_prs: float = 0.0
    trend_composite: float = 0.0
    data_as_of: Optional[str] = None
    data_days_available: Optional[int] = None


class AlertResponse(BaseModel):
    id: str
    repo_id: str
    owner: str
    name: str
    category: str
    alert_type: str
    window_days: int
    headline: str
    metric_value: float
    threshold: float
    baseline_mean: Optional[float] = None
    baseline_stddev: Optional[float] = None
    z_score: Optional[float] = None
    percentile: Optional[float] = None
    is_sustained: bool = False
    momentum_direction: Optional[str] = None
    triggered_at: str
    is_read: bool


class OverviewResponse(BaseModel):
    as_of: str
    total_repos: int          # active repos only (is_active=True)
    discovered_repos: int     # subset that were auto-discovered (not from seed)
    healthy_repos: int        # total active repos with sustainability_label == GREEN
    digest_enabled: bool = False
    top_breakout: List[BreakoutRepo]
    sustainability_ranking: List[SustainabilityEntry]
    category_growth: List[CategoryMetrics]


# Radar is a broad ecosystem ranking feed enriched with batched sparkline telemetry.
class RadarRepo(BaseModel):
    repo_id: str
    owner: str
    name: str
    category: str
    categories: Optional[List[str]] = None
    github_url: str
    description: Optional[str] = None
    trend_score: float
    acceleration: float
    star_velocity_7d: float
    star_velocity_30d: float = 0.0
    breakout_score: float = 0.0
    momentum_stage: str = "emerging"
    sustainability_label: str
    sustainability_score: float
    sustainability_status: str = "Caution"
    age_days: Optional[int] = None
    stars: int = 0
    topics: Optional[list] = None
    primary_language: Optional[str] = None
    sparkline: List[int] = Field(default_factory=list)
    daily_deltas: List[int] = Field(default_factory=list)
    daily_vel_series: List[Optional[float]] = Field(default_factory=list)
    vel: float = 0.0
    is_spike: bool = False
    is_sustained: bool = False
    acceleration_ratio: float = 0.0
    breakout_percentile: int = 0
    breakout_score_normalized: int = 0
    new_contributors_7d: Optional[int] = None
    latest_release_tag: Optional[str] = None
    latest_release_days_ago: Optional[int] = None
    trending_median_velocity: Optional[float] = None
    updated_at: Optional[str] = None


class BreakoutSignal(str, Enum):
    """Human-readable signals attached to each scored repo."""
    STAR_ACCELERATION = "star_acceleration"
    CONSISTENT_GROWTH = "consistent_growth"
    VELOCITY_INFLECTION = "velocity_inflection"
    CONTRIBUTOR_SURGE = "contributor_surge"
    HIGH_NOVELTY = "high_novelty"
    LOW_HEADROOM = "low_headroom"
    FORK_MOMENTUM = "fork_momentum"
    SUSTAINED_VELOCITY = "sustained_velocity"
    PRE_VIRAL = "pre_viral"
    CATEGORY_OUTPACE = "category_outpace"
    MOMENTUM_STALL = "momentum_stall"


class MomentumStage(str, Enum):
    """Lifecycle stage derived from velocity + acceleration signals."""
    DORMANT = "dormant"
    EMERGING = "emerging"
    ACCELERATING = "accelerating"
    PRE_VIRAL = "pre_viral"
    BREAKOUT = "breakout"


# Early Radar is intentionally richer than RadarRepo because it powers
# pre-viral detection and explainable breakout diagnostics.
class EarlyRadarRepo(BaseModel):
    # Core identity
    repo_id: str
    owner: str
    name: str
    category: str
    github_url: str
    primary_language: Optional[str]
    topics: Optional[List[str]]
    age_days: int
    stars: int

    # Raw metric signals
    trend_score: float
    acceleration: float
    star_velocity_7d: float
    star_velocity_30d: float
    contributor_growth_rate: float
    sustainability_score: float
    sustainability_label: str

    # Derived signals
    breakout_score: float = Field(
        description="Composite early-breakout score (0–infinity). Higher = more likely to trend soon."
    )
    novelty_score: float = Field(
        description="0-1. How early you are: 1 = brand-new repo gaining stars, 0 = near max age/stars."
    )
    velocity_ratio: float = Field(
        description="star_velocity_7d / (|star_velocity_30d| + 1). >1 means momentum is accelerating."
    )
    fork_proxy_score: float = Field(
        description=(
            "Proxy for fork momentum: high recent velocity + low star count "
            "suggests developer adoption before mainstream awareness."
        )
    )
    estimated_viral_eta_days: Optional[int] = Field(
        default=None,
        description=(
            "Estimated days to reach 5,000 stars at current 7d velocity. "
            "None if already past threshold or velocity <= 0."
        )
    )

    # Classification
    momentum_stage: MomentumStage = Field(
        description="Lifecycle stage: dormant -> emerging -> accelerating -> pre_viral -> breakout"
    )
    active_signals: List[BreakoutSignal] = Field(
        description="Ordered list of signals contributing to this repo's ranking."
    )

    # Category context
    category_velocity_avg: float = Field(
        default=0.0,
        description="Average weekly star velocity for repos in this category."
    )
    outpaces_category: bool = Field(
        default=False,
        description="True if this repo's 7d velocity beats category average."
    )


_VIRAL_STAR_THRESHOLD = 5000
# Composite breakout weighting (must sum to 1.0)
# - acceleration: 0.26
# - velocity_7d: 0.21
# - inflection: 0.15
# - trend_score: 0.12
# - novelty: 0.06
# - headroom: 0.04
# - contrib_growth: 0.04
# - fork_proxy: 0.02
# - sustained: 0.02
# - consistency: 0.08
_W = {
    "acceleration": 0.26,
    "velocity_7d": 0.21,
    "inflection": 0.15,
    "trend_score": 0.12,
    "novelty": 0.06,
    "headroom": 0.04,
    "contrib_growth": 0.04,
    "fork_proxy": 0.02,
    "sustained": 0.02,
    "consistency": 0.08,
}

assert abs(sum(_W.values()) - 1.0) < 1e-9, "Weights must sum to 1.0"


def _score_velocity_gains(rows_newest_first: list[tuple], window_days: int) -> tuple[float, float, bool]:
    """Compute (consistency_score, avg_daily_gain, is_sustained) from newest-first (captured_at, stars) tuples."""
    chunk = rows_newest_first[:window_days + 1]
    if len(chunk) < 2:
        return 0.0, 0.0, False

    ordered = list(reversed(chunk))
    gains: list[int] = []
    for (_, prev_stars), (_, curr_stars) in zip(ordered, ordered[1:]):
        prev = max(int(prev_stars or 0), 0)
        curr = max(int(curr_stars or 0), 0)
        gains.append(curr - prev)

    if not gains:
        return 0.0, 0.0, False

    positive_days = sum(1 for gain in gains if gain > 0)
    consistency_score = positive_days / len(gains)
    avg_daily_gain = sum(gains) / len(gains)

    if window_days >= 7:
        is_sustained = positive_days >= 5
    else:
        required_positive_days = max(1, math.ceil(window_days * 0.7))
        is_sustained = positive_days >= required_positive_days

    return consistency_score, avg_daily_gain, is_sustained


def _compute_velocity_consistency(repo_id: str, db: Session, days: int = 7) -> tuple[float, float, bool]:
    """Measure whether stars are climbing steadily over the recent N-day window."""
    window_days = max(int(days or 1), 1)
    rows = (
        db.query(DailyMetric.captured_at, DailyMetric.stars)
        .filter(DailyMetric.repo_id == repo_id)
        .order_by(DailyMetric.captured_at.desc())
        .limit(window_days + 1)
        .all()
    )
    return _score_velocity_gains(rows, window_days)


def _compute_velocity_consistency_preloaded(metrics: list[tuple], days: int = 7) -> tuple[float, float, bool]:
    """Measure whether stars are climbing steadily over the recent N-day window using preloaded metrics."""
    window_days = max(int(days or 1), 1)
    return _score_velocity_gains(metrics, window_days)


def _compute_breakout(
    accel: float,
    vel7: float,
    vel30: float,
    trend_score: float,
    contrib_growth: float,
    age_days: int,
    stars: int,
    max_age_days: int,
    max_stars: int,
    consistency_score: float,
) -> tuple[float, float, float, float, Optional[int], List[BreakoutSignal], MomentumStage]:
    """Compute composite early-breakout signals and stage classification."""
    # Guard against malformed or out-of-range numeric inputs from upstream data.
    accel = float(accel or 0.0)
    vel7 = float(vel7 or 0.0)
    vel30 = float(vel30 or 0.0)
    trend_score = float(trend_score or 0.0)
    contrib_growth = float(contrib_growth or 0.0)
    age_days = max(int(age_days or 0), 0)
    stars = max(int(stars or 0), 0)
    max_age_days = max(int(max_age_days or 1), 1)
    max_stars = max(int(max_stars or 1), 1)
    consistency_score = min(max(float(consistency_score or 0.0), 0.0), 1.0)

    velocity_ratio = vel7 / (abs(vel30) + 1.0)
    inflection = max(velocity_ratio - 1.0, 0.0)
    novelty = 1.0 - min(age_days / max_age_days, 1.0)
    headroom = 1.0 - min(stars / max_stars, 1.0)
    fork_proxy = vel7 / math.log1p(max(stars, 1))
    sustained = 1.0 if vel30 > 0 else 0.0

    breakout_score = (
        math.log1p(max(accel, 0.0)) * _W["acceleration"]
        + math.log1p(max(vel7, 0.0)) * _W["velocity_7d"]
        + inflection * _W["inflection"]
        + max(trend_score, 0.0) * _W["trend_score"]
        + novelty * _W["novelty"]
        + headroom * _W["headroom"]
        + min(max(contrib_growth, 0.0), 1.0) * _W["contrib_growth"]
        + math.log1p(max(fork_proxy, 0.0)) * _W["fork_proxy"]
        + sustained * _W["sustained"]
        + consistency_score * _W["consistency"]
    )

    stars_needed = _VIRAL_STAR_THRESHOLD - stars
    if stars >= _VIRAL_STAR_THRESHOLD or vel7 <= 0:
        eta: Optional[int] = None
    else:
        daily_rate = vel7 / 7.0
        eta = int(math.ceil(stars_needed / daily_rate))
        eta = min(eta, 9999)

    signals: List[BreakoutSignal] = []
    if accel > 0.5:
        signals.append(BreakoutSignal.STAR_ACCELERATION)
    if consistency_score > 0.7:
        signals.append(BreakoutSignal.CONSISTENT_GROWTH)
    if inflection > 0.5:
        signals.append(BreakoutSignal.VELOCITY_INFLECTION)
    if contrib_growth > 0.3:
        signals.append(BreakoutSignal.CONTRIBUTOR_SURGE)
    if novelty > 0.7:
        signals.append(BreakoutSignal.HIGH_NOVELTY)
    if fork_proxy > 1.0:
        signals.append(BreakoutSignal.FORK_MOMENTUM)
    if sustained:
        signals.append(BreakoutSignal.SUSTAINED_VELOCITY)
    if eta is not None and eta <= 14:
        signals.append(BreakoutSignal.PRE_VIRAL)
    if headroom < 0.2:
        signals.append(BreakoutSignal.LOW_HEADROOM)
    if vel7 > 0 and velocity_ratio < 0.5:
        signals.append(BreakoutSignal.MOMENTUM_STALL)

    if vel7 <= 0 and accel <= 0:
        stage = MomentumStage.DORMANT
    elif eta is not None and eta <= 14:
        stage = MomentumStage.PRE_VIRAL
    elif accel > 1.0 or inflection > 1.0:
        stage = MomentumStage.BREAKOUT
    elif accel > 0.3 or inflection > 0.3:
        stage = MomentumStage.ACCELERATING
    else:
        stage = MomentumStage.EMERGING

    return (
        breakout_score,
        novelty,
        velocity_ratio,
        fork_proxy,
        eta,
        signals,
        stage,
    )


def _category_velocity_cache_key_builder(
    func: Callable[..., object],
    namespace: str = "",
    *,
    request: object = None,
    response: object = None,
    args: Optional[tuple] = None,
    kwargs: Optional[dict] = None,
) -> str:
    """Cache key that ignores DB session identity and buckets by scored_date."""
    del func, request, response
    args = args or ()
    kwargs = kwargs or {}

    scored_date = kwargs.get("scored_date")
    if scored_date is None and len(args) >= 2:
        scored_date = args[1]

    if isinstance(scored_date, date):
        scored_date_key = scored_date.isoformat()
    else:
        scored_date_key = str(scored_date or date.today().isoformat())

    return f"{namespace}:category-velocity:{scored_date_key}"


@cache(expire=3600, namespace="dashboard", key_builder=_category_velocity_cache_key_builder)  # pyright: ignore[reportArgumentType]
async def _build_category_velocity_map(db: Session, scored_date: date) -> dict[str, float]:
    return await asyncio.to_thread(_build_category_velocity_map_uncached, db, scored_date)


def _build_category_velocity_map_uncached(db: Session, scored_date: date) -> dict[str, float]:
    """Build per-category average 7d velocity map for peer-relative scoring."""
    subq = _latest_metric_subquery(db, scored_date)
    rows = (
        db.query(
            Repository.category,
            func.avg(subq.c.star_velocity_7d).label("avg_vel"),
        )
        .outerjoin(subq, Repository.id == subq.c.repo_id)
        .filter(Repository.is_active == True)  # noqa: E712
        .group_by(Repository.category)
        .all()
    )
    return {category: float(avg_vel or 0.0) for category, avg_vel in rows}


# ─── Endpoints ───────────────────────────────────────────────────────────────

def _overview_cache_key_builder(
    func: Callable,
    namespace: str = "",
    *,
    request = None,
    response = None,
    args: Optional[tuple] = None,
    kwargs: Optional[dict] = None,
) -> str:
    del func, request, response, args
    kwargs = kwargs or {}
    p = kwargs.get("period") or "7d"
    v = kwargs.get("vertical") or "all"
    return f"{namespace}:overview:{p}:{v}"


_last_complete_lock = threading.Lock()
_last_complete_cache: dict[int, tuple[float, Optional[date]]] = {}


def _last_complete_snapshot_date(db: Session) -> Optional[date]:
    """
    Return the most recent DailyMetric date whose distinct repo count is at least
    50% of the peak count across ALL snapshot dates (holds even after 30+ partial days).
    Cached in-process for 60s on persistent databases.
    """
    use_cache = not _is_ephemeral_sqlite(db)
    cache_key = id(db.get_bind()) if use_cache else 0
    if use_cache:
        now_mono = _time.monotonic()
        with _last_complete_lock:
            cached = _last_complete_cache.get(cache_key)
            if cached and (now_mono - cached[0]) < _TELEMETRY_META_TTL_S:
                return cached[1]

    date_expr = func.date(DailyMetric.captured_at)
    all_date_counts = (
        db.query(
            date_expr.label("d"),
            func.count(func.distinct(DailyMetric.repo_id)).label("repo_cnt"),
        )
        .group_by(date_expr)
        .order_by(date_expr.desc())
        .all()
    )
    result: Optional[date] = None
    if all_date_counts:
        max_cnt = max(row.repo_cnt for row in all_date_counts)
        min_complete_cnt = max(1, int(max_cnt * 0.5))
        for row in all_date_counts:
            if row.repo_cnt >= min_complete_cnt:
                d_val = row.d
                result = date.fromisoformat(d_val) if isinstance(d_val, str) else d_val
                break

    if use_cache:
        with _last_complete_lock:
            _last_complete_cache[cache_key] = (_time.monotonic(), result)
    return result


def _load_category_growth_metrics(db: Session, period_days: int = 7) -> List[CategoryMetrics]:
    """Load pre-aggregated category growth from CategoryMetricDaily with live compute fallback."""
    last_complete = _last_complete_snapshot_date(db)
    recent_q = (
        db.query(
            CategoryMetricDaily.date,
            func.count(CategoryMetricDaily.category).label("cat_count"),
            func.coalesce(func.sum(CategoryMetricDaily.repo_count), 0).label("repo_sum"),
        )
        .filter(CategoryMetricDaily.period_days == period_days)
    )
    if last_complete is not None:
        recent_q = recent_q.filter(CategoryMetricDaily.date <= last_complete)
    recent_dates = (
        recent_q
        .group_by(CategoryMetricDaily.date)
        .order_by(CategoryMetricDaily.date.desc())
        .limit(7)
        .all()
    )
    selected_date = None
    if recent_dates:
        max_cats = max(row.cat_count for row in recent_dates)
        min_complete_cats = max(1, int(max_cats * 0.5))
        for row in recent_dates:
            if row.cat_count >= min_complete_cats:
                selected_date = row.date
                break

    cached = []
    if selected_date:
        cached = (
            db.query(CategoryMetricDaily)
            .filter_by(date=selected_date, period_days=period_days)
            .all()
        )
    if cached:
        earliest_dm_dt = db.query(func.min(DailyMetric.captured_at)).scalar()
        effective_date = last_complete if last_complete is not None else selected_date
        data_as_of = effective_date.isoformat()
        data_days_available = (
            max((effective_date - earliest_dm_dt.date()).days, 0)
            if earliest_dm_dt
            else 0
        )
        return [
            CategoryMetrics(
                category=c.category,
                total_stars=c.total_stars,
                total_contributors=c.total_contributors,
                total_merged_prs=c.total_merged_prs,
                weekly_velocity=c.weekly_velocity,
                mom_growth_pct=c.mom_growth_pct,
                repo_count=c.repo_count,
                period_star_gain=c.period_star_gain,
                period_pr_gain=c.period_pr_gain,
                avg_open_prs=c.avg_open_prs,
                trend_composite=c.trend_composite,
                data_as_of=data_as_of,
                data_days_available=data_days_available,
            )
            for c in sorted(cached, key=lambda x: x.trend_composite, reverse=True)
        ]
    return [CategoryMetrics(**c) for c in compute_category_growth(days=period_days, db=db)]


@router.get("/overview", response_model=OverviewResponse)
@cache(expire=300, namespace="dashboard", key_builder=_overview_cache_key_builder)
def get_overview(
    vertical: Optional[str] = Query(None, description="Optional vertical to filter overview metrics"),
    period: str = Query("7d", description="1d | 7d | 30d | 90d | 365d | 3y | 5y"),
    db: Session = Depends(get_db),
):
    """
    Ecosystem overview: category heatmap data, top-10 breakout repos,
    sustainability rankings.
    """
    latest_date = _latest_scored_date(db)

    if not isinstance(vertical, str):
        vertical = None

    vertical_cats = resolve_vertical_categories(vertical)

    # Top 10 breakout repos (trend_score > 0)
    breakout_q = (
        db.query(
            Repository.id,
            Repository.owner,
            Repository.name,
            Repository.category,
            Repository.categories,
            Repository.github_url,
            Repository.age_days,
            Repository.primary_language,
            ComputedMetric.trend_score,
            ComputedMetric.acceleration,
            ComputedMetric.star_velocity_7d,
            ComputedMetric.sustainability_label,
        )
        .join(ComputedMetric, Repository.id == ComputedMetric.repo_id)
        .filter(Repository.is_active == True)  # noqa: E712
        .filter(ComputedMetric.date == latest_date)
        .filter(ComputedMetric.trend_score > 0)
    )
    dialect_name = db.bind.dialect.name if db.bind else None
    if (v_clause := vertical_filter_clause(Repository, vertical, include_categories_json=True, dialect_name=dialect_name)) is not None:
        breakout_q = breakout_q.filter(v_clause)
    breakout_rows = breakout_q.order_by(ComputedMetric.trend_score.desc()).limit(10).all()

    breakout_detected = []
    for (id, owner, name, cat, cats, github_url, age_days, primary_language,
         ts, accel, vel, sl) in breakout_rows:
        breakout_detected.append(BreakoutRepo(
            repo_id=id,
            owner=owner,
            name=name,
            category=cat,
            categories=cats or ([cat] if cat else []),
            github_url=github_url,
            trend_score=ts or 0.0,
            acceleration=accel or 0.0,
            star_velocity_7d=vel or 0.0,
            sustainability_label=sl or "YELLOW",
            age_days=age_days,
            primary_language=primary_language,
        ))

    # Top 20 sustainability repos (sustainability_score > 0)
    sustain_q = (
        db.query(
            Repository.id,
            Repository.owner,
            Repository.name,
            Repository.category,
            ComputedMetric.sustainability_score,
            ComputedMetric.sustainability_label,
            ComputedMetric.trend_score,
        )
        .join(ComputedMetric, Repository.id == ComputedMetric.repo_id)
        .filter(Repository.is_active == True)  # noqa: E712
        .filter(ComputedMetric.date == latest_date)
        .filter(ComputedMetric.sustainability_score > 0)
    )
    if vertical_cats:
        sustain_q = sustain_q.filter(Repository.category.in_(vertical_cats))
    sustain_rows = sustain_q.order_by(ComputedMetric.sustainability_score.desc()).limit(20).all()

    sustain_scored = []
    for (id, owner, name, cat, ss, sl, ts) in sustain_rows:
        sustain_scored.append(SustainabilityEntry(
            repo_id=id,
            owner=owner,
            name=name,
            category=cat,
            sustainability_score=ss or 0.0,
            sustainability_label=sl or "YELLOW",
            trend_score=ts or 0.0,
        ))

    days = PERIOD_DAYS.get(period, 7)
    cat_metrics = _load_category_growth_metrics(db, period_days=days)

    if vertical_cats:
        cat_metrics = [c for c in cat_metrics if c.category in vertical_cats]

    total_q = db.query(Repository).filter(Repository.is_active == True)  # noqa: E712
    discovered_q = (
        db.query(Repository)
        .filter(Repository.is_active == True, Repository.source == "auto_discovered")  # noqa: E712
    )
    healthy_q = (
        db.query(ComputedMetric.repo_id)
        .join(Repository, Repository.id == ComputedMetric.repo_id)
        .filter(Repository.is_active == True)  # noqa: E712
        .filter(ComputedMetric.date == latest_date)
        .filter(ComputedMetric.sustainability_label == "GREEN")
    )
    if vertical_cats:
        total_q = total_q.filter(Repository.category.in_(vertical_cats))
        discovered_q = discovered_q.filter(Repository.category.in_(vertical_cats))
        healthy_q = healthy_q.filter(Repository.category.in_(vertical_cats))

    total_repos = total_q.count()
    discovered_repos = discovered_q.count()
    healthy_repos = healthy_q.count()

    from app.services.email_service import validate_email_config
    digest_enabled, _ = validate_email_config()
    as_of_ts = _latest_telemetry_timestamp(db, fallback_date=latest_date)

    return OverviewResponse(
        as_of=as_of_ts,
        total_repos=total_repos,
        discovered_repos=discovered_repos,
        healthy_repos=healthy_repos,
        digest_enabled=digest_enabled,
        top_breakout=breakout_detected[:10],
        sustainability_ranking=sustain_scored[:20],
        category_growth=cat_metrics,
    )


def _radar_cache_key_builder(
    func: Callable,
    namespace: str = "",
    *,
    request = None,
    response = None,
    args: Optional[tuple] = None,
    kwargs: Optional[dict] = None,
) -> str:
    del func, request, response, args
    kwargs = kwargs or {}
    new_only = kwargs.get("new_only", False)
    stage = kwargs.get("stage") or "all"
    category = kwargs.get("category") or "All"
    vertical = kwargs.get("vertical") or "None"
    sort_by = kwargs.get("sort_by", "trend_score")
    sort_dir = kwargs.get("sort_dir", "desc")
    limit = kwargs.get("limit", 50)
    q = kwargs.get("q") or ""
    return f"{namespace}:radar:{stage}:{new_only}:{category}:{vertical}:{sort_by}:{sort_dir}:{limit}:{q}"


@router.get("/radar", response_model=List[RadarRepo])
@cache(expire=180, namespace="dashboard", key_builder=_radar_cache_key_builder)
async def get_breakout_radar(
    new_only: bool = Query(False, description="Only repos younger than 180 days"),
    stage: str = Query("all", description="Signal stage: all | breakout | early"),
    category: Optional[str] = Query(None, description="Filter by category"),
    vertical: Optional[str] = Query(None, description="Filter by vertical"),
    sort_by: str = Query("trend_score", description="Sort field"),
    sort_dir: str = Query("desc", description="Sort direction"),
    limit: int = Query(50, le=200),
    q: Optional[str] = Query(None, description="Optional search filter on owner/name/description"),
    db: Session = Depends(get_db),
):
    """
    Breakout Radar — repos ranked by selected sort field and filtered by stage/vertical/category,
    enriched with batched 14-day sparkline telemetry and real GitHub creation age.
    """
    if not isinstance(new_only, bool):
        new_only = False
    if not isinstance(stage, str):
        stage = "all"
    if not isinstance(category, str):
        category = None
    if not isinstance(vertical, str):
        vertical = None
    if not isinstance(sort_by, str):
        sort_by = "trend_score"
    if not isinstance(sort_dir, str):
        sort_dir = "desc"
    if not isinstance(limit, int):
        limit = 50
    if not isinstance(q, str):
        q = None

    latest_date, max_dm_dt, as_of_iso = await asyncio.to_thread(_fetch_telemetry_meta, db)
    updated_at_ts = as_of_iso or latest_date.isoformat()
    now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff_dt = (max_dm_dt or now_utc) - timedelta(days=21)

    dialect_name = db.bind.dialect.name if db.bind else None
    subq = _latest_metric_subquery(db, latest_date)
    effective_stars_expr = _correlated_effective_stars_expr(db)

    stage_norm = stage.strip().lower()
    base_query = db.query(
        Repository.id.label("id"),
        Repository.owner.label("owner"),
        Repository.name.label("name"),
        Repository.category.label("category"),
        Repository.categories.label("categories"),
        Repository.github_url.label("github_url"),
        Repository.description.label("description"),
        Repository.github_created_at.label("github_created_at"),
        Repository.age_days.label("age_days"),
        Repository.last_fetched_at.label("last_fetched_at"),
        effective_stars_expr.label("effective_stars"),
        Repository.topics.label("topics"),
        Repository.primary_language.label("primary_language"),
        subq.c.trend_score.label("trend_score"),
        subq.c.acceleration.label("acceleration"),
        subq.c.star_velocity_7d.label("star_velocity_7d"),
        subq.c.star_velocity_30d.label("star_velocity_30d"),
        subq.c.contributor_growth_rate.label("contributor_growth_rate"),
        subq.c.sustainability_score.label("sustainability_score"),
        subq.c.sustainability_label.label("sustainability_label"),
    )
    if stage_norm in ("early", "breakout"):
        base_query = base_query.join(subq, Repository.id == subq.c.repo_id)
    else:
        base_query = base_query.outerjoin(subq, Repository.id == subq.c.repo_id)

    query = base_query.filter(Repository.is_active == True)  # noqa: E712

    if stage_norm == "early":
        query = query.filter(
            Repository.stars_snapshot < 1000,
            effective_stars_expr > 0,
            effective_stars_expr < 1000,
            or_(
                subq.c.star_velocity_7d > 0,
                subq.c.acceleration > 0,
                subq.c.trend_score > 0,
            ),
        )
    elif stage_norm == "breakout":
        query = query.filter(
            effective_stars_expr > 0,
            or_(
                subq.c.acceleration > 0,
                subq.c.trend_score > 0,
                subq.c.star_velocity_7d > 0,
            ),
        )
    else:
        query = query.filter(effective_stars_expr > 0)

    if new_only:
        cutoff_180d = now_utc - timedelta(days=180)
        query = query.filter(
            or_(
                Repository.github_created_at >= cutoff_180d,
                (Repository.github_created_at.is_(None) & (Repository.age_days > 0) & (Repository.age_days <= 180)),
            )
        )

    if q and q.strip():
        q_clean = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Repository.owner.ilike(q_clean),
                Repository.name.ilike(q_clean),
                Repository.description.ilike(q_clean),
            )
        )

    if category and category.lower() != "all":
        cat_clean = category.strip()
        query = query.filter(
            or_(
                Repository.category.ilike(f"%{cat_clean}%"),
                Repository.categories.cast(String).ilike(f"%{cat_clean}%"),
            )
        )
    elif (v_clause := vertical_filter_clause(Repository, vertical, include_categories_json=True, dialect_name=dialect_name)) is not None:
        query = query.filter(v_clause)

    # Dynamic sorting
    sort_col_map = {
        "trend_score": subq.c.trend_score,
        "acceleration": subq.c.acceleration,
        "star_velocity_7d": subq.c.star_velocity_7d,
        "sustainability_score": subq.c.sustainability_score,
        "age_days": Repository.age_days,
        "stars": effective_stars_expr,
    }
    if sort_by == "breakout_score":
        if sort_dir == "asc":
            query = query.order_by(
                func.coalesce(subq.c.acceleration, 0).asc(),
                func.coalesce(subq.c.star_velocity_7d, 0).asc(),
                func.coalesce(subq.c.trend_score, 0).asc(),
            )
        else:
            query = query.order_by(
                func.coalesce(subq.c.acceleration, 0).desc(),
                func.coalesce(subq.c.star_velocity_7d, 0).desc(),
                func.coalesce(subq.c.trend_score, 0).desc(),
            )
    else:
        sort_col = sort_col_map.get(sort_by, subq.c.trend_score)
        if sort_dir == "asc":
            query = query.order_by(sort_col.asc().nulls_last())
        else:
            query = query.order_by(sort_col.desc().nulls_last())

    query = query.order_by(effective_stars_expr.desc().nulls_last())

    fetch_cap = min(max(limit * 2, 60), 150) if limit <= 150 else min(limit, 200)

    series_by_repo: dict[str, list[tuple]] = {}
    fallback_lang_by_repo: dict[str, str] = {}
    daily_deltas_by_repo: dict[str, list[int]] = {}
    new_contribs_by_repo: dict[str, Optional[int]] = {}
    releases_by_repo: dict[str, tuple[str, int]] = {}

    if dialect_name == "postgresql":
        from sqlalchemy.dialects.postgresql import aggregate_order_by

        top_cte = query.limit(fetch_cap).cte("top_candidates")
        dm_inner = (
            select(
                DailyMetric.captured_at.label("captured_at"),
                DailyMetric.stars.label("stars"),
                DailyMetric.daily_star_delta.label("daily_star_delta"),
                DailyMetric.contributors.label("contributors"),
            )
            .where(
                DailyMetric.repo_id == top_cte.c.id,
                DailyMetric.captured_at >= cutoff_dt,
            )
            .order_by(DailyMetric.captured_at.desc())
            .limit(14)
            .correlate(top_cte)
            .subquery("dm_inner")
        )
        dm_lat = (
            select(
                func.json_agg(
                    aggregate_order_by(
                        func.json_build_array(
                            dm_inner.c.captured_at,
                            dm_inner.c.stars,
                            dm_inner.c.daily_star_delta,
                            dm_inner.c.contributors,
                        ),
                        dm_inner.c.captured_at.desc(),
                    )
                ).label("dm_points")
            )
            .select_from(dm_inner)
            .lateral("dm_lat")
        )
        rel_lat = (
            select(
                RepoRelease.tag_name.label("rel_tag"),
                RepoRelease.published_at.label("rel_pub"),
            )
            .where(RepoRelease.repo_id == top_cte.c.id)
            .order_by(RepoRelease.published_at.desc())
            .limit(1)
            .correlate(top_cte)
            .lateral("rel_lat")
        )
        lang_lat = (
            select(DailyMetric.language_breakdown.label("fallback_lang_json"))
            .where(
                top_cte.c.primary_language.is_(None),
                DailyMetric.repo_id == top_cte.c.id,
                DailyMetric.language_breakdown.isnot(None),
            )
            .order_by(DailyMetric.captured_at.desc())
            .limit(1)
            .correlate(top_cte)
            .lateral("lang_lat")
        )
        combined_q = select(
            top_cte,
            dm_lat.c.dm_points,
            rel_lat.c.rel_tag,
            rel_lat.c.rel_pub,
            lang_lat.c.fallback_lang_json,
        ).select_from(
            top_cte.outerjoin(dm_lat, text("true"))
            .outerjoin(rel_lat, text("true"))
            .outerjoin(lang_lat, text("true"))
        )
        full_rows = await asyncio.to_thread(lambda: db.execute(combined_q).all())

        rows = [r[:20] for r in full_rows]
        for r in full_rows:
            repo_id = r[0]
            dm_points_raw = r[20]
            rel_tag = r[21]
            rel_pub = r[22]
            fallback_lang_json = r[23]

            if dm_points_raw:
                pts = [
                    (pt[0], int(pt[1] or 0), int(pt[2] or 0), int(pt[3]) if pt[3] is not None else None)
                    for pt in dm_points_raw
                ]
                s_list, d_list, nc = _summarize_daily_points(pts)
                series_by_repo[repo_id] = s_list
                daily_deltas_by_repo[repo_id] = d_list
                new_contribs_by_repo[repo_id] = nc

            if rel_tag:
                pub_dt = _to_utc_naive(rel_pub)
                days_ago = max((now_utc - pub_dt).days, 0) if pub_dt is not None else 0
                releases_by_repo[repo_id] = (rel_tag, days_ago)

            if fallback_lang_json:
                extracted = _extract_primary_language(None, fallback_lang_json)
                if extracted:
                    fallback_lang_by_repo[repo_id] = extracted

        deduped_rows: dict[str, tuple] = {}
        seen_fingerprints: set[tuple[str, int, str]] = set()
        for row in rows:
            key = _repo_key(row[1], row[2])
            if key in deduped_rows:
                continue
            fp_name = (row[2] or "").strip().lower()
            fp_stars = int(row[10] or 0)
            fp_desc = (row[6] or "").strip()[:120].lower()
            fp = (fp_name, fp_stars, fp_desc)
            if fp_desc and fp in seen_fingerprints:
                continue
            seen_fingerprints.add(fp)
            deduped_rows[key] = row

        candidate_rows = list(deduped_rows.values())
    else:
        rows = await asyncio.to_thread(query.limit(fetch_cap).all)

        deduped_rows = {}
        seen_fingerprints = set()
        for row in rows:
            key = _repo_key(row[1], row[2])
            if key in deduped_rows:
                continue
            fp_name = (row[2] or "").strip().lower()
            fp_stars = int(row[10] or 0)
            fp_desc = (row[6] or "").strip()[:120].lower()
            fp = (fp_name, fp_stars, fp_desc)
            if fp_desc and fp in seen_fingerprints:
                continue
            seen_fingerprints.add(fp)
            deduped_rows[key] = row

        candidate_rows = list(deduped_rows.values())
        candidate_ids = [row[0] for row in candidate_rows]

        series_by_repo, fallback_lang_by_repo, daily_deltas_by_repo, new_contribs_by_repo = await asyncio.to_thread(
            _fetch_batched_daily_telemetry, db, candidate_ids, 14, cutoff_dt
        )
        releases_by_repo = await asyncio.to_thread(
            _fetch_batched_latest_releases, db, candidate_ids, now_utc
        )

    max_stars_in_batch = max((int(row[10] or 0) for row in candidate_rows), default=1)
    candidates: list[RadarRepo] = []
    for (
        repo_id, owner, name, cat, cats, github_url, description,
        gh_created_at, stored_age_days, last_fetched_at, effective_stars,
        topics_raw, primary_language, ts, accel, vel7, vel30, contrib_growth, ss, sl
    ) in candidate_rows:
        eff_stars = int(effective_stars or 0)
        if eff_stars <= 0:
            continue

        eff_age = _compute_effective_age_days(gh_created_at, stored_age_days, last_fetched_at, now_utc)
        repo_series = series_by_repo.get(repo_id, [])
        consistency_score, _, _ = _compute_velocity_consistency_preloaded(repo_series, days=7)
        sparkline = [pt_stars for _, pt_stars in reversed(repo_series)]

        ts_val = float(ts or 0.0)
        accel_val = float(accel or 0.0)
        vel7_val = float(vel7 or 0.0)
        vel30_val = float(vel30 or 0.0)
        contrib_val = float(contrib_growth or 0.0)
        ss_val = float(ss or 0.0)
        sl_val = sl or "YELLOW"

        breakout_val, _, _, _, _, _, m_stage = _compute_breakout(
            accel=accel_val,
            vel7=vel7_val,
            vel30=vel30_val,
            trend_score=ts_val,
            contrib_growth=contrib_val,
            age_days=eff_age if eff_age is not None else 180,
            stars=eff_stars,
            max_age_days=365,
            max_stars=max(max_stars_in_batch, 1000),
            consistency_score=consistency_score,
        )

        lang_val = (primary_language.strip() if isinstance(primary_language, str) and primary_language.strip() else None)
        if not lang_val:
            lang_val = fallback_lang_by_repo.get(repo_id)

        d_deltas = daily_deltas_by_repo.get(repo_id, [0, 0, 0, 0, 0, 0, 0])
        avg_last_3 = sum(d_deltas[-3:]) / 3.0
        avg_prior_4 = sum(d_deltas[:4]) / 4.0
        accel_ratio = round(avg_last_3 / max(avg_prior_4, 1.0), 2)
        rel_info = releases_by_repo.get(repo_id)
        parsed_topics = _parse_topics(topics_raw)
        canonical_cat = normalize_vertical(
            full_name=f"{owner}/{name}",
            raw_category=cat,
            topics=parsed_topics,
            description=description,
            language=lang_val,
        )
        vel_series = compute_trailing_3d_vel_series(d_deltas)
        vel_val = round(float(vel_series[-1] or 0.0), 2)
        stage_floor = EARLY_VELOCITY_FLOOR if stage == "early" else DEFAULT_VELOCITY_FLOOR
        sustained_info = evaluate_sustained_and_spike(d_deltas, stage_floor)

        candidates.append(RadarRepo(
            repo_id=repo_id,
            owner=owner,
            name=name,
            category=canonical_cat,
            categories=[canonical_cat],
            github_url=github_url,
            description=description,
            trend_score=round(ts_val, 4),
            acceleration=round(accel_val, 2),
            star_velocity_7d=round(vel7_val, 2),
            star_velocity_30d=round(vel30_val, 2),
            breakout_score=round(breakout_val, 4),
            momentum_stage=m_stage.value,
            sustainability_label=sl_val,
            sustainability_score=round(ss_val, 4),
            sustainability_status=_sustainability_status(sl_val),
            age_days=eff_age,
            stars=eff_stars,
            topics=parsed_topics,
            primary_language=lang_val,
            sparkline=sparkline,
            daily_deltas=d_deltas,
            daily_vel_series=vel_series,
            vel=vel_val,
            is_spike=bool(sustained_info["is_spike"]),
            is_sustained=bool(sustained_info["sustained"]),
            acceleration_ratio=accel_ratio,
            breakout_percentile=0,
            breakout_score_normalized=0,
            new_contributors_7d=new_contribs_by_repo.get(repo_id),
            latest_release_tag=rel_info[0] if rel_info else None,
            latest_release_days_ago=rel_info[1] if rel_info else None,
            trending_median_velocity=None,
            updated_at=updated_at_ts,
        ))

    # Compute winsorized non-saturating 0-100 breakout score within the active stage slice.
    if candidates:
        winsorized = compute_winsorized_scores([c.breakout_score for c in candidates])
        for item, score_val in zip(candidates, winsorized):
            item.breakout_score_normalized = score_val
            item.breakout_percentile = score_val

    reverse_sort = sort_dir != "asc"
    if sort_by == "age_days":
        with_age = [r for r in candidates if r.age_days is not None]
        without_age = [r for r in candidates if r.age_days is None]
        with_age.sort(key=lambda r: r.age_days or 0, reverse=reverse_sort)
        ranked = with_age + without_age
    else:
        ranked = sorted(
            candidates,
            key=lambda r: float(getattr(r, sort_by, r.trend_score) or 0.0),
            reverse=reverse_sort,
        )
    return ranked[:limit]


def _map_to_early_category(db_cat: str) -> str:
    if not db_cat:
        return "model_training"
    db_cat_lower = db_cat.lower()
    if "llm model" in db_cat_lower:
        return "model_training"
    if "inference" in db_cat_lower or "serving" in db_cat_lower or "runtime" in db_cat_lower:
        return "inference_serving"
    if "data engineering" in db_cat_lower or "data & infra" in db_cat_lower or "data pipeline" in db_cat_lower or "data & infrastructure" in db_cat_lower:
        return "data_pipeline"
    if "vector database" in db_cat_lower:
        return "vector_database"
    if "evaluation" in db_cat_lower:
        return "evaluation"
    if "agent framework" in db_cat_lower or "agent" in db_cat_lower:
        return "agents_orchestration"
    if "fine-tuning" in db_cat_lower or "fine_tuning" in db_cat_lower:
        return "fine_tuning"
    if "multimodal" in db_cat_lower:
        return "multimodal"
    if "rlhf" in db_cat_lower or "alignment" in db_cat_lower:
        return "rlhf_alignment"
    if "distributed compute" in db_cat_lower or "infrastructure" in db_cat_lower:
        return "deployment_infra"
    if "model context protocol" in db_cat_lower or "mcp" in db_cat_lower:
        return "model_context_protocol"
    if "devtools" in db_cat_lower or "developer-tools" in db_cat_lower:
        return "devtools"
    if "security" in db_cat_lower:
        return "security"
    if "oss tools" in db_cat_lower or "oss_tools" in db_cat_lower:
        return "oss_tools"
    if "blockchain" in db_cat_lower:
        return "blockchain"
    if "web" in db_cat_lower:
        return "web_mobile"
    if "creative" in db_cat_lower or "game" in db_cat_lower:
        return "creative"
    if "science" in db_cat_lower:
        return "science"
    for ec in [
        "model_training", "inference_serving", "data_pipeline", "vector_database",
        "evaluation", "agents_orchestration", "fine_tuning", "multimodal",
        "rlhf_alignment", "deployment_infra", "model_context_protocol", "devtools",
        "security", "oss_tools", "blockchain", "web_mobile", "creative", "science"
    ]:
        if ec == db_cat_lower or ec.replace("_", " ") == db_cat_lower:
            return ec
    return db_cat


def _early_radar_cache_key_builder(
    func: Callable,
    namespace: str = "",
    *,
    request = None,
    response = None,
    args: Optional[tuple] = None,
    kwargs: Optional[dict] = None,
) -> str:
    del func, request, response, args
    kwargs = kwargs or {}
    params = [
        str(kwargs.get("max_age_days", 180)),
        str(kwargs.get("min_age_days", 3)),
        str(kwargs.get("max_stars", 50000)),
        str(kwargs.get("min_stars", 10)),
        str(kwargs.get("min_acceleration", 0.0)),
        str(kwargs.get("min_star_velocity_7d", 0.0)),
        str(kwargs.get("min_velocity_ratio", 0.0)),
        str(kwargs.get("min_breakout_score", 0.0)),
        str(kwargs.get("min_sustainability_score", 0.0)),
        str(kwargs.get("require_contributor_growth", False)),
        str(kwargs.get("require_fork_momentum", False)),
        str(kwargs.get("require_sustained_velocity", False)),
        str(kwargs.get("require_consistent_growth", False)),
        str(kwargs.get("category") or "None"),
        str(kwargs.get("vertical") or "None"),
        str(kwargs.get("language") or "None"),
        str(kwargs.get("topics") or "None"),
        str(kwargs.get("momentum_stage") or "None"),
        str(kwargs.get("require_pre_viral", False)),
        str(kwargs.get("sort_by", "breakout_score")),
        str(kwargs.get("limit", 50)),
    ]
    return f"{namespace}:early-radar:{':'.join(params)}"


@router.get("/early-radar", response_model=List[EarlyRadarRepo])
@cache(expire=300, namespace="dashboard", key_builder=_early_radar_cache_key_builder)
async def get_early_radar(
    max_age_days: int = Query(
        180,
        description="Max repo age in days. Keep low to surface truly early repos.",
    ),
    min_age_days: int = Query(
        3,
        description="Min repo age in days to avoid one-day noise.",
    ),
    max_stars: int = Query(
        50000,
        description="Ceiling star count to surface pre-viral repos.",
    ),
    min_stars: int = Query(
        10,
        description="Floor star count to remove low-signal placeholders.",
    ),
    min_acceleration: float = Query(
        0.0,
        description="Minimum acceleration score.",
    ),
    min_star_velocity_7d: float = Query(
        0.0,
        description="Minimum 7-day star velocity.",
    ),
    min_velocity_ratio: float = Query(
        0.0,
        description="Minimum vel7d/(|vel30d|+1) ratio. >1 indicates upward inflection.",
    ),
    min_breakout_score: float = Query(
        0.0,
        description="Minimum composite breakout score.",
    ),
    min_sustainability_score: float = Query(
        0.0,
        description="Minimum sustainability score.",
    ),
    require_contributor_growth: bool = Query(
        False,
        description="Require contributor_growth_rate > 0.",
    ),
    require_fork_momentum: bool = Query(
        False,
        description="Require FORK_MOMENTUM signal.",
    ),
    require_sustained_velocity: bool = Query(
        False,
        description="Require positive 30-day velocity.",
    ),
    require_consistent_growth: bool = Query(
        False,
        description="Require star growth on at least 5 of the last 7 days.",
    ),
    category: Optional[str] = Query(None, description="Filter by category"),
    vertical: Optional[str] = Query(None, description="Filter by vertical: ai_ml | devtools | data_infra | etc."),
    language: Optional[str] = Query(
        None,
        description="Filter by primary language (case-insensitive exact match).",
    ),
    topics: Optional[str] = Query(
        None,
        description="Comma-separated topic keywords. Matches ANY keyword.",
    ),
    momentum_stage: Optional[MomentumStage] = Query(
        None,
        description="Filter stage: dormant | emerging | accelerating | pre_viral | breakout",
    ),
    require_pre_viral: bool = Query(
        False,
        description="Only return repos projected to hit 5,000 stars within 14 days.",
    ),
    sort_by: str = Query(
        "breakout_score",
        description="breakout_score | acceleration | star_velocity_7d | velocity_ratio | novelty_score | trend_score",
    ),
    limit: int = Query(50, le=100),
    db: Session = Depends(get_db),
) -> List[EarlyRadarRepo]:
    """
    Enhanced Early Radar feed focused on newly trending repositories.

    Uses a 10-signal composite breakout score with transparent active signals,
    stage classification, peer-category context, and robust deduplication.
    """
    # Direct in-process calls can pass FastAPI Query objects as defaults.
    # Normalise to plain values so this function remains reusable in scripts/tests.
    if not isinstance(category, str):
        category = None
    if not isinstance(vertical, str):
        vertical = None
    if not isinstance(language, str):
        language = None
    if not isinstance(topics, str):
        topics = None
    if not isinstance(sort_by, str):
        sort_by = "breakout_score"
    if not isinstance(momentum_stage, MomentumStage):
        momentum_stage = None
    if not isinstance(max_age_days, int):
        max_age_days = 180
    if not isinstance(min_age_days, int):
        min_age_days = 3
    if not isinstance(max_stars, int):
        max_stars = 50000
    if not isinstance(min_stars, int):
        min_stars = 10
    if not isinstance(limit, int):
        limit = 50
    if not isinstance(min_acceleration, (int, float)):
        min_acceleration = 0.0
    if not isinstance(min_star_velocity_7d, (int, float)):
        min_star_velocity_7d = 0.0
    if not isinstance(min_velocity_ratio, (int, float)):
        min_velocity_ratio = 0.0
    if not isinstance(min_breakout_score, (int, float)):
        min_breakout_score = 0.0
    if not isinstance(min_sustainability_score, (int, float)):
        min_sustainability_score = 0.0
    if not isinstance(require_contributor_growth, bool):
        require_contributor_growth = False
    if not isinstance(require_fork_momentum, bool):
        require_fork_momentum = False
    if not isinstance(require_sustained_velocity, bool):
        require_sustained_velocity = False
    if not isinstance(require_consistent_growth, bool):
        require_consistent_growth = False
    if not isinstance(require_pre_viral, bool):
        require_pre_viral = False

    latest_date = await asyncio.to_thread(_latest_scored_date, db)
    cat_velocity_map_raw = await _build_category_velocity_map(db, latest_date)
    if isinstance(cat_velocity_map_raw, dict):
        cat_velocity_map: dict[str, float] = cat_velocity_map_raw
    else:
        # Fallback when cache middleware returns a non-dict payload.
        cat_velocity_map = _build_category_velocity_map_uncached(db, latest_date)
    subq = _latest_metric_subquery(db, latest_date)
    latest_dm_subq = _latest_daily_stars_subquery(db)
    effective_stars_expr = _effective_stars_expr(latest_dm_subq)

    q = (
        db.query(
            Repository.id,
            Repository.owner,
            Repository.name,
            Repository.category,
            Repository.github_url,
            Repository.primary_language,
            Repository.topics,
            Repository.age_days,
            effective_stars_expr.label("effective_stars"),
            subq.c.trend_score,
            subq.c.acceleration,
            subq.c.star_velocity_7d,
            subq.c.star_velocity_30d,
            subq.c.contributor_growth_rate,
            subq.c.sustainability_score,
            subq.c.sustainability_label,
        )
        .outerjoin(subq, Repository.id == subq.c.repo_id)
        .outerjoin(latest_dm_subq, Repository.id == latest_dm_subq.c.repo_id)
        .filter(
            Repository.is_active == True,  # noqa: E712
            effective_stars_expr > 0,
            effective_stars_expr >= min_stars,
            effective_stars_expr <= max_stars,
            or_(Repository.age_days == 0, Repository.age_days >= min_age_days),
            or_(Repository.age_days == 0, Repository.age_days <= max_age_days),
        )
    )

    db_categories_map = {
        "model_training": ["LLM Models", "Distributed Compute / Infra", "AI / ML", "model_training"],
        "inference_serving": ["Inference Engines", "Model Serving / Runtimes", "inference_serving"],
        "data_pipeline": ["Data Engineering", "Data & Infra", "Data & Infrastructure", "Data Pipeline", "data_pipeline"],
        "vector_database": ["Vector Databases", "Vector Database", "vector_database"],
        "evaluation": ["Evaluation Frameworks", "Evaluation Framework", "evaluation"],
        "agents_orchestration": ["Agent Frameworks", "Agent Framework", "agents_orchestration"],
        "fine_tuning": ["Fine-tuning Toolkits", "Fine-tuning", "fine_tuning"],
        "multimodal": ["AI / ML", "multimodal"],
        "rlhf_alignment": ["AI / ML", "rlhf_alignment"],
        "deployment_infra": ["Distributed Compute / Infra", "Data & Infra", "Data & Infrastructure", "deployment_infra"],
        "model_context_protocol": ["Model Context Protocol", "MCP Tools", "model_context_protocol"],
        "oss_tools": ["OSS Tools", "oss_tools"],
        "devtools": ["DevTools", "devtools"],
        "security": ["Security", "security"],
    }

    if category:
        cats = db_categories_map.get(category, [category])
        q = q.filter(Repository.category.in_(cats))
    elif (v_clause := vertical_filter_clause(Repository, vertical)) is not None:
        q = q.filter(v_clause)
    if language:
        q = q.filter(func.lower(Repository.primary_language) == language.strip().lower())

    rows = await asyncio.to_thread(q.all)

    # Pre-load recent daily metrics (last 8 days) only for the filtered repos in one query
    # to avoid the N+1 query loop when computing velocity consistency. Run in thread.
    from collections import defaultdict
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=9)
    repo_ids = [row[0] for row in rows]
    
    def _run_metrics_query():
        if not repo_ids:
            return []
        return (
            db.query(DailyMetric.repo_id, DailyMetric.captured_at, DailyMetric.stars)
            .filter(
                DailyMetric.repo_id.in_(repo_ids),
                DailyMetric.captured_at >= cutoff_date.replace(tzinfo=None)
            )
            .order_by(DailyMetric.captured_at.desc())
            .all()
        )
        
    daily_metrics_rows = await asyncio.to_thread(_run_metrics_query)
    daily_metrics_by_repo = defaultdict(list)
    for row in daily_metrics_rows:
        daily_metrics_by_repo[row.repo_id].append((row.captured_at, row.stars))

    topic_keywords: List[str] = []
    if topics:
        topic_keywords = [item.strip().lower() for item in topics.split(",") if item.strip()]

    deduped: dict[str, dict] = {}

    for (repo_id, owner, name, category_val, github_url, primary_language, topics_raw, age_days_val, stars_snapshot_val,
         ts, accel, vel7, vel30, contrib_growth, ss, sl) in rows:
        ts = float(ts or 0.0)
        accel = float(accel or 0.0)
        vel7 = float(vel7 or 0.0)
        vel30 = float(vel30 or 0.0)
        contrib_growth = float(contrib_growth or 0.0)
        ss = float(ss or 0.0)
        stars = stars_snapshot_val or 0

        if accel < min_acceleration:
            continue
        if vel7 < min_star_velocity_7d:
            continue
        if ss < min_sustainability_score:
            continue
        if require_contributor_growth and contrib_growth <= 0:
            continue
        if require_sustained_velocity and vel30 <= 0:
            continue
        if vel7 <= 0 and accel <= 0:
            continue

        consistency_score, _avg_daily_gain, is_sustained = _compute_velocity_consistency_preloaded(
            daily_metrics_by_repo.get(repo_id, []), days=7
        )
        if require_consistent_growth and not is_sustained:
            continue

        repo_topics = _parse_topics(topics_raw)
        if topic_keywords:
            repo_topics_lc = [topic.lower() for topic in repo_topics]
            if not any(any(keyword in topic for topic in repo_topics_lc) for keyword in topic_keywords):
                continue

        (
            breakout_score,
            novelty_score,
            velocity_ratio,
            fork_proxy,
            eta,
            signals,
            stage,
        ) = _compute_breakout(
            accel=accel,
            vel7=vel7,
            vel30=vel30,
            trend_score=ts,
            contrib_growth=contrib_growth,
            age_days=age_days_val,
            stars=stars,
            max_age_days=max_age_days,
            max_stars=max_stars,
            consistency_score=consistency_score,
        )

        if velocity_ratio < min_velocity_ratio:
            continue
        if breakout_score < min_breakout_score:
            continue
        if require_fork_momentum and BreakoutSignal.FORK_MOMENTUM not in signals:
            continue
        if require_pre_viral and stage != MomentumStage.PRE_VIRAL:
            continue
        if momentum_stage and stage != momentum_stage:
            continue

        category_velocity_avg = cat_velocity_map.get(category_val, 0.0)
        outpaces_category = vel7 > category_velocity_avg and category_velocity_avg > 0
        if outpaces_category and BreakoutSignal.CATEGORY_OUTPACE not in signals:
            signals.append(BreakoutSignal.CATEGORY_OUTPACE)

        candidate = EarlyRadarRepo(
            repo_id=repo_id,
            owner=owner,
            name=name,
            category=_map_to_early_category(category_val),
            github_url=github_url,
            primary_language=primary_language,
            topics=repo_topics,
            age_days=age_days_val,
            stars=stars,
            trend_score=ts,
            acceleration=accel,
            star_velocity_7d=vel7,
            star_velocity_30d=vel30,
            contributor_growth_rate=contrib_growth,
            sustainability_score=ss,
            sustainability_label=sl or "YELLOW",
            breakout_score=round(breakout_score, 6),
            novelty_score=round(novelty_score, 4),
            velocity_ratio=round(velocity_ratio, 4),
            fork_proxy_score=round(fork_proxy, 4),
            estimated_viral_eta_days=eta,
            momentum_stage=stage,
            active_signals=signals,
            category_velocity_avg=round(category_velocity_avg, 4),
            outpaces_category=outpaces_category,
        )

        key = _repo_key(owner, name)
        existing = deduped.get(key)
        if not existing or breakout_score > existing["score"]:
            deduped[key] = {"repo": candidate, "score": breakout_score}

    sort_key_map = {
        "breakout_score": lambda repo: repo.breakout_score,
        "acceleration": lambda repo: repo.acceleration,
        "star_velocity_7d": lambda repo: repo.star_velocity_7d,
        "velocity_ratio": lambda repo: repo.velocity_ratio,
        "novelty_score": lambda repo: repo.novelty_score,
        "trend_score": lambda repo: repo.trend_score,
    }
    sort_fn = sort_key_map.get(sort_by, sort_key_map["breakout_score"])

    ranked = sorted(
        (item["repo"] for item in deduped.values()),
        key=sort_fn,
        reverse=True,
    )
    return ranked[:limit]


def _cat_metrics_cache_key_builder(
    func: Callable,
    namespace: str = "",
    *,
    request = None,
    response = None,
    args: Optional[tuple] = None,
    kwargs: Optional[dict] = None,
) -> str:
    del func, request, response, args
    kwargs = kwargs or {}
    p = kwargs.get("period") or "7d"
    v = kwargs.get("vertical") or "all"
    return f"{namespace}:categories:{p}:{v}"


@router.get("/categories", response_model=List[CategoryMetrics])
@cache(expire=900, namespace="dashboard", key_builder=_cat_metrics_cache_key_builder)
def get_category_metrics(
    period: str = Query("7d", description="1d | 7d | 30d | 90d | 365d | 3y | 5y"),
    vertical: Optional[str] = Query(None, description="Optional vertical to filter categories"),
    db: Session = Depends(get_db),
):
    """Category-level aggregated growth metrics.

    Reads from the pre-aggregated `category_metrics_daily` cache when
    available (written at 00:30 UTC by run_daily_scoring), otherwise falls
    back to live SQLite/SQLAlchemy computation.  Cache reads are ~10 ms vs ~200 ms live.
    """
    days = PERIOD_DAYS.get(period, 7)
    results = _load_category_growth_metrics(db, period_days=days)

    if not isinstance(vertical, str):
        vertical = None

    if vertical_cats := resolve_vertical_categories(vertical):
        vertical_set = set(vertical_cats)
        results = [c for c in results if c.category in vertical_set]

    return results


@router.get("/alerts", response_model=List[AlertResponse])
@cache(expire=60, namespace="dashboard")
def get_alerts(
    unread_only: bool = Query(False, description="Return only unread alerts"),
    limit: int = Query(20, le=500),
    db: Session = Depends(get_db),
):
    """
    Returns recent trend alerts — star spikes, momentum surges, etc.
    Alerts are generated by run_daily_scoring and persist in trend_alerts.
    Mark as read via PATCH /dashboard/alerts/{id}/read.
    """
    q = (
        db.query(TrendAlert, Repository.owner, Repository.name, Repository.category)
        .join(Repository, TrendAlert.repo_id == Repository.id)
        .order_by(TrendAlert.triggered_at.desc())
    )
    if unread_only:
        q = q.filter(TrendAlert.is_read == False)  # noqa: E712
    rows = q.limit(limit).all()

    return [
        AlertResponse(
            id=alert.id,
            repo_id=alert.repo_id,
            owner=owner,
            name=name,
            category=category,
            alert_type=alert.alert_type,
            window_days=alert.window_days,
            headline=alert.headline,
            metric_value=alert.metric_value,
            threshold=alert.threshold,
            baseline_mean=alert.baseline_mean,
            baseline_stddev=alert.baseline_stddev,
            z_score=alert.z_score,
            percentile=alert.percentile,
            is_sustained=alert.is_sustained,
            momentum_direction=alert.momentum_direction,
            triggered_at=alert.triggered_at.isoformat(),
            is_read=alert.is_read,
        )
        for alert, owner, name, category in rows
    ]


@router.patch("/alerts/read-all")
def mark_all_alerts_read(
    db: Session = Depends(get_db),
):
    """Mark all unread alerts as read in one shot."""
    db.query(TrendAlert).filter(TrendAlert.is_read == False).update({"is_read": True})  # noqa: E712
    db.commit()
    return {"dismissed": True}


@router.patch("/alerts/{alert_id}/read", response_model=AlertResponse)
def mark_alert_read(
    alert_id: str,
    db: Session = Depends(get_db),
):
    """Mark a single alert as read."""
    alert = db.query(TrendAlert).filter_by(id=alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.is_read = True
    db.commit()
    db.refresh(alert)
    repo = db.query(Repository).filter_by(id=alert.repo_id).first()
    return AlertResponse(
        id=alert.id,
        repo_id=alert.repo_id,
        owner=repo.owner if repo else "",
        name=repo.name if repo else "",
        category=repo.category if repo else "",
        alert_type=alert.alert_type,
        window_days=alert.window_days,
        headline=alert.headline,
        metric_value=alert.metric_value,
        threshold=alert.threshold,
        baseline_mean=alert.baseline_mean,
        baseline_stddev=alert.baseline_stddev,
        z_score=alert.z_score,
        percentile=alert.percentile,
        is_sustained=alert.is_sustained,
        momentum_direction=alert.momentum_direction,
        triggered_at=alert.triggered_at.isoformat(),
        is_read=alert.is_read,
    )


# ─── Period Leaderboard ───────────────────────────────────────────────────────

PERIOD_DAYS: dict[str, int] = {
    "1d":  1,
    "7d":  7,
    "30d": 30,
    "90d": 90,
    "365d": 365,
    "3y":  365 * 3,
    "5y":  365 * 5,
}


class LeaderboardEntry(BaseModel):
    rank: int
    repo_id: str
    owner: str
    name: str
    category: str
    categories: Optional[List[str]] = None
    github_url: str
    primary_language: Optional[str]
    age_days: int
    current_stars: int
    star_gain: int          # stars gained in the period (or absolute stars if no history)
    star_gain_pct: float    # % growth over the period
    current_forks: int
    sustainability_label: str
    sustainability_score: float
    trend_score: float
    description: Optional[str] = None
    open_issues: Optional[int] = None
    watchers: Optional[int] = None
    topics: Optional[List[str]] = None
    created_at: Optional[str] = None
    pushed_at: Optional[str] = None
    star_gain_label: Optional[str] = None  # e.g. "4,557 stars today" from GitHub Trending


class LeaderboardResponse(BaseModel):
    period: str
    period_days: int
    as_of: str
    has_history: bool       # False = ranking by absolute stars (no historical delta)
    source: str             # "github_search" or "db"
    entries: List[LeaderboardEntry]


_LEADERBOARD_CACHE_TTL_SECS = 180
_LEADERBOARD_GITHUB_DEADLINE_SECS = 8.0


def _leaderboard_cache_key_builder(
    func: Callable,
    namespace: str = "",
    *,
    request = None,
    response = None,
    args: Optional[tuple] = None,
    kwargs: Optional[dict] = None,
) -> str:
    del func, request, response, args
    kwargs = kwargs or {}
    p = kwargs.get("window") or kwargs.get("period") or "7d"
    c = kwargs.get("category") or "all"
    v = kwargs.get("vertical") or "all"
    l = kwargs.get("limit") or 30
    return f"{namespace}:leaderboard:{p}:{c}:{v}:{l}"


@router.get("/leaderboard", response_model=LeaderboardResponse)
async def get_leaderboard(
    period: str = Query("7d", description="1d | 7d | 30d | 90d | 365d | 3y | 5y"),
    category: Optional[str] = Query(None, description="Filter by AI/ML sub-category"),
    vertical: Optional[str] = Query(None, description="ai_ml | devtools | web_mobile | data_infra | security | oss_tools | blockchain | science | creative | all"),
    limit: int = Query(30, le=100),
    window: Optional[str] = Query(None, include_in_schema=False),
    db: Session = Depends(get_db),
    request: Request = None,
    response: Response = None,
):
    """
    Returns the top repos for the selected time window.

    Source: Repodar Database (ComputedMetric + DailyMetric history) with fallback
    to GitHub Search API if no tracked repositories match the filter criteria.

    Uses the exact same `dashboard` namespace and `_leaderboard_cache_key_builder`
    cache key as `@cache(expire=180)`, but only stores complete responses so
    partial GitHub fallbacks or degraded DB fallbacks are never cached.
    """
    import time
    from fastapi_cache import FastAPICache

    if not isinstance(vertical, str):
        vertical = None
    if not isinstance(category, str):
        category = None
    if not isinstance(window, str):
        window = None
    if not isinstance(period, str):
        period = "7d"
    if window and window.strip():
        period = window.strip()
    if not isinstance(limit, int):
        try:
            limit = int(getattr(limit, "default", 30))
        except Exception:
            limit = 30

    # Manual cache lookup preserving exact FastAPICache prefix/namespace/key format
    cache_backend = None
    cache_coder = None
    cache_key = None
    cache_status_header = "X-FastAPI-Cache"
    skip_cache_read = False
    try:
        cache_backend = FastAPICache.get_backend()
        cache_coder = FastAPICache.get_coder()
        cache_status_header = FastAPICache.get_cache_status_header()
        prefix = FastAPICache.get_prefix()
        cache_key = _leaderboard_cache_key_builder(
            get_leaderboard,
            f"{prefix}:dashboard",
            request=request,
            response=response,
            kwargs={
                "period": period,
                "category": category,
                "vertical": vertical,
                "limit": limit,
                "window": window,
            },
        )
        req_headers = getattr(request, "headers", None) or {}
        skip_cache_read = req_headers.get("Cache-Control") == "no-cache"
        if not skip_cache_read and cache_backend is not None and cache_coder is not None:
            ttl, cached = await cache_backend.get_with_ttl(cache_key)
            if cached is not None:
                etag = f"W/{hash(cached)}"
                if response is not None:
                    response.headers.update({
                        "Cache-Control": f"max-age={ttl}",
                        "ETag": etag,
                        cache_status_header: "HIT",
                    })
                if req_headers.get("if-none-match") == etag and response is not None:
                    response.status_code = 304
                    return response
                return cache_coder.decode_as_type(cached, type_=LeaderboardResponse)
    except Exception:
        # Cache may be uninitialized in unit tests; proceed uncached.
        cache_backend = None
        cache_coder = None
        cache_key = None

    async def _store_if_complete(result: LeaderboardResponse, is_complete: bool) -> LeaderboardResponse:
        if is_complete and cache_backend is not None and cache_coder is not None and cache_key:
            try:
                encoded = cache_coder.encode(result)
                await cache_backend.set(cache_key, encoded, _LEADERBOARD_CACHE_TTL_SECS)
                if response is not None:
                    response.headers.update({
                        "Cache-Control": f"max-age={_LEADERBOARD_CACHE_TTL_SECS}",
                        "ETag": f"W/{hash(encoded)}",
                        cache_status_header: "MISS",
                    })
            except Exception as cache_err:
                logger.warning("Failed writing leaderboard cache key '%s': %s", cache_key, cache_err)
        elif not is_complete and response is not None:
            response.headers.update({
                "Cache-Control": "no-store",
                cache_status_header: "BYPASS",
            })
        return result

    days = PERIOD_DAYS.get(period, 7)
    scored_date, max_dm_dt, _ = await asyncio.to_thread(_fetch_telemetry_meta, db)
    dialect_name = db.bind.dialect.name if db.bind else None

    cm_subq = _latest_metric_subquery(db, scored_date)

    repo_q = (
        db.query(
            Repository.id.label("id"),
            Repository.owner.label("owner"),
            Repository.name.label("name"),
            Repository.category.label("category"),
            Repository.categories.label("categories"),
            Repository.github_url.label("github_url"),
            Repository.primary_language.label("primary_language"),
            Repository.age_days.label("age_days"),
            Repository.stars_snapshot.label("stars_snapshot"),
            Repository.description.label("description"),
            Repository.topics.label("topics"),
            cm_subq.c.trend_score.label("trend_score"),
            cm_subq.c.acceleration.label("acceleration"),
            cm_subq.c.star_velocity_7d.label("star_velocity_7d"),
            cm_subq.c.star_velocity_30d.label("star_velocity_30d"),
            cm_subq.c.sustainability_score.label("sustainability_score"),
            cm_subq.c.sustainability_label.label("sustainability_label"),
        )
        .outerjoin(cm_subq, Repository.id == cm_subq.c.repo_id)
        .filter(Repository.is_active == True)  # noqa: E712
    )

    if category and category.strip() and category != "All":
        cat_clean = category.strip()
        repo_q = repo_q.filter(
            or_(
                Repository.category.ilike(f"%{cat_clean}%"),
                Repository.categories.cast(String).ilike(f"%{cat_clean}%"),
            )
        )
    elif (v_clause := vertical_filter_clause(Repository, vertical, include_categories_json=True, dialect_name=dialect_name)) is not None:
        repo_q = repo_q.filter(v_clause)

    if period == "1d":
        repo_q = repo_q.order_by(
            func.coalesce(cm_subq.c.acceleration, 0).desc(),
            func.coalesce(cm_subq.c.trend_score, 0).desc(),
            Repository.stars_snapshot.desc(),
        )
    elif period == "7d":
        repo_q = repo_q.order_by(
            func.coalesce(cm_subq.c.star_velocity_7d, 0).desc(),
            func.coalesce(cm_subq.c.trend_score, 0).desc(),
            Repository.stars_snapshot.desc(),
        )
    elif period in ("30d", "90d"):
        repo_q = repo_q.order_by(
            func.coalesce(cm_subq.c.star_velocity_30d, 0).desc(),
            func.coalesce(cm_subq.c.trend_score, 0).desc(),
            Repository.stars_snapshot.desc(),
        )
    else:  # "365d", "3y", "5y", "all_time"
        repo_q = repo_q.order_by(
            Repository.stars_snapshot.desc(),
            func.coalesce(cm_subq.c.trend_score, 0).desc(),
        )

    def _build_db_entries(rows_list) -> list[LeaderboardEntry]:
        built: list[LeaderboardEntry] = []
        for i, row in enumerate(rows_list):
            (
                _repo_id,
                owner,
                name,
                repo_cat,
                repo_cats,
                github_url,
                primary_language,
                age_days,
                stars_snapshot,
                description,
                topics_raw,
                trend_val,
                accel_val,
                vel7_val,
                vel30_val,
                sust_score_val,
                sust_label_val,
                dm_stars,
                dm_forks,
                dm_open_issues,
            ) = row

            curr_stars = dm_stars if dm_stars is not None else (stars_snapshot or 0)
            curr_forks = dm_forks if dm_forks is not None else 0
            open_issues = dm_open_issues

            vel_7d = vel7_val or 0.0
            vel_30d = vel30_val or 0.0
            accel = accel_val or 0.0
            trend = trend_val or 0.0
            sust_score = sust_score_val or 0.0
            sust_label = sust_label_val or "YELLOW"

            if period == "7d":
                gain = int(round(vel_7d))
                gain_label = f"+{gain:,} stars this week" if gain > 0 else f"{gain:,} stars"
            elif period == "30d":
                gain = int(round(vel_30d))
                gain_label = f"+{gain:,} stars this month" if gain > 0 else f"{gain:,} stars"
            elif period == "1d":
                gain = int(round(accel)) if accel > 0 else int(round(vel_7d / 7.0))
                gain_label = f"+{gain:,} stars today" if gain > 0 else f"{gain:,} stars"
            else:
                gain = curr_stars
                gain_label = f"{curr_stars:,} stars"

            base_stars = max(1, curr_stars - gain) if (curr_stars - gain) > 0 else curr_stars
            pct = round((gain / base_stars) * 100, 2) if base_stars > 0 else 0.0

            built.append(LeaderboardEntry(
                rank=i + 1,
                repo_id=f"{owner}/{name}",
                owner=owner,
                name=name,
                category=repo_cat,
                categories=repo_cats or ([repo_cat] if repo_cat else []),
                github_url=github_url,
                primary_language=primary_language,
                age_days=age_days,
                current_stars=curr_stars,
                star_gain=gain,
                star_gain_pct=pct,
                current_forks=curr_forks,
                sustainability_label=sust_label,
                sustainability_score=round(sust_score, 3),
                trend_score=round(trend, 1),
                description=description,
                open_issues=open_issues,
                topics=_parse_topics(topics_raw),
                star_gain_label=gain_label,
            ))
        return built

    async def _execute_lb_query(q):
        if dialect_name == "postgresql":
            top_subq = q.limit(limit).subquery("lb_top")
            dm_lat = (
                select(
                    DailyMetric.stars.label("dm_stars"),
                    DailyMetric.forks.label("dm_forks"),
                    DailyMetric.open_issues.label("dm_open_issues"),
                )
                .where(DailyMetric.repo_id == top_subq.c.id)
                .order_by(DailyMetric.captured_at.desc())
                .limit(1)
                .correlate(top_subq)
                .lateral("dm_lat")
            )
            lb_q = select(
                top_subq,
                dm_lat.c.dm_stars,
                dm_lat.c.dm_forks,
                dm_lat.c.dm_open_issues,
            ).select_from(top_subq.outerjoin(dm_lat, text("true")))
            return await asyncio.to_thread(lambda: db.execute(lb_q).all())
        base_rows = await asyncio.to_thread(q.limit(limit).all)
        dm_map: dict[str, tuple[int, int, Optional[int]]] = {}
        if base_rows:
            repo_ids = [r[0] for r in base_rows]
            rn = func.row_number().over(
                partition_by=DailyMetric.repo_id,
                order_by=DailyMetric.captured_at.desc(),
            ).label("rn")
            dm_q = db.query(
                DailyMetric.repo_id.label("repo_id"),
                DailyMetric.stars.label("stars"),
                DailyMetric.forks.label("forks"),
                DailyMetric.open_issues.label("open_issues"),
                rn,
            ).filter(DailyMetric.repo_id.in_(repo_ids))
            if max_dm_dt is not None:
                dm_q = dm_q.filter(DailyMetric.captured_at >= max_dm_dt - timedelta(days=max(days, 30)))
            ranked_dm = dm_q.subquery()
            dm_rows = await asyncio.to_thread(
                lambda: db.query(
                    ranked_dm.c.repo_id,
                    ranked_dm.c.stars,
                    ranked_dm.c.forks,
                    ranked_dm.c.open_issues,
                )
                .filter(ranked_dm.c.rn == 1)
                .all()
            )
            dm_map = {r[0]: (r[1], r[2], r[3]) for r in dm_rows}
        return [(*r, *dm_map.get(r[0], (None, None, None))) for r in base_rows]

    rows = await _execute_lb_query(repo_q)

    if rows:
        result = LeaderboardResponse(
            period=period,
            period_days=days,
            as_of=scored_date.isoformat(),
            has_history=True,
            source="db",
            entries=_build_db_entries(rows),
        )
        return await _store_if_complete(result, is_complete=True)

    # Fallback to GitHub Search / Trending if DB has no matches (priority=True + E2E deadline)
    from app.services import github_search

    gh_status: dict = {}
    gh_deadline = time.monotonic() + _LEADERBOARD_GITHUB_DEADLINE_SECS
    raw_repos = await github_search.search_top_repos(
        period,
        limit=limit,
        category_filter=category,
        vertical=vertical,
        priority=True,
        deadline=gh_deadline,
        status_tracker=gh_status,
    )

    if raw_repos:
        is_complete = (
            (
                gh_status.get("total_batches", 0) > 0
                and gh_status.get("completed_batches", 0) == gh_status.get("total_batches", 0)
                and not gh_status.get("timed_out")
                and not gh_status.get("rate_limited")
                and not gh_status.get("errors")
            )
            if gh_status
            else True
        )
        entries = [
            LeaderboardEntry(**github_search.normalize_search_result(repo, rank=i + 1, period=period))
            for i, repo in enumerate(raw_repos)
        ]
        result = LeaderboardResponse(
            period=period,
            period_days=days,
            as_of=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            has_history=False,
            source="github_search",
            entries=entries,
        )
        return await _store_if_complete(result, is_complete=is_complete)

    # Degraded broadened local DB fallback if category sub-filter missed and GitHub timed out/rate-limited
    if category and category.strip() and category != "All":
        cat_clean = category.strip()
        broadened_q = (
            db.query(
                Repository.id.label("id"),
                Repository.owner.label("owner"),
                Repository.name.label("name"),
                Repository.category.label("category"),
                Repository.categories.label("categories"),
                Repository.github_url.label("github_url"),
                Repository.primary_language.label("primary_language"),
                Repository.age_days.label("age_days"),
                Repository.stars_snapshot.label("stars_snapshot"),
                Repository.description.label("description"),
                Repository.topics.label("topics"),
                cm_subq.c.trend_score.label("trend_score"),
                cm_subq.c.acceleration.label("acceleration"),
                cm_subq.c.star_velocity_7d.label("star_velocity_7d"),
                cm_subq.c.star_velocity_30d.label("star_velocity_30d"),
                cm_subq.c.sustainability_score.label("sustainability_score"),
                cm_subq.c.sustainability_label.label("sustainability_label"),
            )
            .outerjoin(cm_subq, Repository.id == cm_subq.c.repo_id)
            .filter(
                Repository.is_active == True,  # noqa: E712
                or_(
                    Repository.topics.cast(String).ilike(f"%{cat_clean}%"),
                    Repository.description.ilike(f"%{cat_clean}%"),
                    Repository.name.ilike(f"%{cat_clean}%"),
                ),
            )
            .order_by(Repository.stars_snapshot.desc())
        )
        broadened_rows = await _execute_lb_query(broadened_q)
        if broadened_rows:
            result = LeaderboardResponse(
                period=period,
                period_days=days,
                as_of=scored_date.isoformat(),
                has_history=True,
                source="db",
                entries=_build_db_entries(broadened_rows),
            )
            return await _store_if_complete(result, is_complete=False)

    raise HTTPException(
        status_code=503,
        detail="Upstream GitHub data is temporarily unavailable or rate-limited. Please retry shortly.",
        headers={"Retry-After": "15", "Cache-Control": "no-store"},
    )


# ─── Language & Tech Stack Radar ─────────────────────────────────────────────

class LanguageStat(BaseModel):
    language: str
    repo_count: int
    total_stars: int
    avg_trend_score: float
    avg_sustainability_score: float
    weekly_star_velocity: float        # sum of 7d star velocities across repos
    growth_rank: int                   # 1 = fastest growing language this week
    categories: List[str]              # distinct categories using this language
    top_repo: Optional[str] = None     # owner/name of highest-trend repo


@router.get("/languages", response_model=List[LanguageStat])
@cache(expire=300, namespace="dashboard")
async def get_language_radar(
    min_repos: int = Query(2, description="Only languages with at least N repos"),
    db: Session = Depends(get_db),
):
    """
    Tech Stack Radar — aggregates programming languages across all active
    tracked repos and ranks them by combined star velocity + trend score.

    Returns languages sorted by total weekly star velocity (descending).
    This surfaces which programming languages are growing fastest in the
    AI/ML ecosystem — no competitor offers this view.
    """
    import json as _json

    if db.bind.dialect.name == "postgresql":
        def _fetch_from_mv():
            from sqlalchemy import text
            sql = """
                SELECT language, repo_count, total_stars, avg_trend_score,
                       avg_sustainability_score, weekly_star_velocity, top_repo, categories
                FROM mv_language_radar
            """
            return db.execute(text(sql)).all()

        mv_rows = await asyncio.to_thread(_fetch_from_mv)
        result = []
        filtered_mv = [r for r in mv_rows if r.repo_count >= min_repos and r.language and r.language.strip()]
        filtered_mv.sort(key=lambda x: x.weekly_star_velocity, reverse=True)

        for rank, r in enumerate(filtered_mv, start=1):
            cats = [c.strip() for c in r.categories.split(",") if c.strip()] if r.categories else []
            result.append(LanguageStat(
                language=r.language,
                repo_count=r.repo_count,
                total_stars=r.total_stars or 0,
                avg_trend_score=round(r.avg_trend_score or 0.0, 6),
                avg_sustainability_score=round(r.avg_sustainability_score or 0.0, 4),
                weekly_star_velocity=round(r.weekly_star_velocity or 0.0, 2),
                growth_rank=rank,
                categories=sorted(list(set(cats))),
                top_repo=r.top_repo,
            ))
        return result

    def _fetch_radar_data():
        latest_date = _latest_scored_date(db)

        # Get active repo IDs first to scope queries and use index seeks/scans
        active_repos = db.query(Repository.id).filter(Repository.is_active == True).all()  # noqa: E712
        active_repo_ids = [r[0] for r in active_repos]
        if not active_repo_ids:
            return [], []

        # Get all active repos with their latest computed metrics
        subq = (
            db.query(
                ComputedMetric.repo_id,
                ComputedMetric.trend_score,
                ComputedMetric.star_velocity_7d,
                ComputedMetric.sustainability_score,
            )
            .filter(
                ComputedMetric.repo_id.in_(active_repo_ids),
                ComputedMetric.date == latest_date
            )
            .subquery()
        )

        rows = (
            db.query(Repository, subq)
            .filter(Repository.is_active == True)  # noqa: E712
            .outerjoin(subq, Repository.id == subq.c.repo_id)
            .all()
        )

        # Also pull latest DailyMetric for language_breakdown JSON
        latest_dm_subq = _latest_daily_captured_subquery(db, active_repo_ids)
        dm_rows = (
            db.query(DailyMetric.repo_id, DailyMetric.language_breakdown)
            .filter(DailyMetric.repo_id.in_(active_repo_ids))
            .join(
                latest_dm_subq,
                (DailyMetric.repo_id == latest_dm_subq.c.repo_id) &
                (DailyMetric.captured_at == latest_dm_subq.c.max_captured_at),
            )
            .all()
        )
        return rows, dm_rows

    rows, dm_rows = await asyncio.to_thread(_fetch_radar_data)
    lang_breakdown_map: dict[str, dict] = {}
    for repo_id, lb_json in dm_rows:
        if lb_json:
            if isinstance(lb_json, dict):
                lang_breakdown_map[repo_id] = lb_json
            else:
                try:
                    lang_breakdown_map[repo_id] = _json.loads(lb_json)
                except Exception:
                    pass

    # Aggregate per language
    lang_data: dict[str, dict] = {}

    for row in rows:
        repo = row[0]
        ts = row[2] or 0.0
        vel = row[3] or 0.0
        ss = row[4] or 0.0

        # Primary language contributes as the "main" language
        langs: set[str] = set()
        if repo.primary_language:
            langs.add(repo.primary_language)

        # Secondary: top language from breakdown (by % share), if different
        lb = lang_breakdown_map.get(repo.id, {})
        if lb:
            top_lang = max(lb, key=lambda k: lb[k], default=None)
            if top_lang and top_lang != repo.primary_language:
                langs.add(top_lang)

        for lang in langs:
            if lang not in lang_data:
                lang_data[lang] = {
                    "repo_count": 0,
                    "total_stars": 0,
                    "trend_scores": [],
                    "sustainability_scores": [],
                    "weekly_star_velocity": 0.0,
                    "categories": set(),
                    "top_repo": None,
                    "top_ts": -1.0,
                }
            d = lang_data[lang]
            d["repo_count"] += 1
            d["trend_scores"].append(ts)
            d["sustainability_scores"].append(ss)
            d["weekly_star_velocity"] += vel
            d["categories"].add(repo.category)
            if ts > d["top_ts"]:
                d["top_ts"] = ts
                d["top_repo"] = f"{repo.owner}/{repo.name}"

    # Filter + sort by weekly star velocity descending
    filtered = {
        lang: d for lang, d in lang_data.items()
        if d["repo_count"] >= min_repos and lang.strip()
    }
    sorted_langs = sorted(
        filtered.items(),
        key=lambda x: x[1]["weekly_star_velocity"],
        reverse=True,
    )

    result = []
    for rank, (lang, d) in enumerate(sorted_langs, start=1):
        n = d["repo_count"] or 1
        avg_ts = sum(d["trend_scores"]) / n
        avg_ss = sum(d["sustainability_scores"]) / n
        result.append(LanguageStat(
            language=lang,
            repo_count=d["repo_count"],
            total_stars=d["total_stars"],
            avg_trend_score=round(avg_ts, 6),
            avg_sustainability_score=round(avg_ss, 4),
            weekly_star_velocity=round(d["weekly_star_velocity"], 2),
            growth_rank=rank,
            categories=sorted(d["categories"]),
            top_repo=d["top_repo"],
        ))

    return result


@router.get("/debug-db", dependencies=[Depends(require_admin_key)])
def debug_db(db: Session = Depends(get_db)):
    today = date.today()
    
    today_dm_count = db.query(DailyMetric).filter(func.date(DailyMetric.captured_at) == today).count()
    today_cm_count = db.query(ComputedMetric).filter(ComputedMetric.date == today).count()
    
    total_repos = db.query(Repository).count()
    active_repos = db.query(Repository).filter(Repository.is_active == True).count()
    total_dms = db.query(DailyMetric).count()
    total_cms = db.query(ComputedMetric).count()
    
    sample_cms = db.query(ComputedMetric).filter(ComputedMetric.date == today).limit(5).all()
    sample_cm_list = []
    for cm in sample_cms:
        repo = db.query(Repository).filter(Repository.id == cm.repo_id).first()
        sample_cm_list.append({
            "repo": f"{repo.owner}/{repo.name}" if repo else cm.repo_id,
            "trend_score": cm.trend_score,
            "sustainability_score": cm.sustainability_score,
            "sustainability_label": cm.sustainability_label,
        })
        
    return {
        "today": str(today),
        "total_repos": total_repos,
        "active_repos": active_repos,
        "total_dms": total_dms,
        "total_cms": total_cms,
        "today_dm_count": today_dm_count,
        "today_cm_count": today_cm_count,
        "sample_cms_today": sample_cm_list,
    }


@router.get("/logs", dependencies=[Depends(require_admin_key)])
def get_logs():
    import os
    log_path = "./pipeline.log"
    if os.path.exists(log_path):
        with open(log_path, "r") as f:
            lines = f.readlines()
        return {"logs": [line.strip() for line in lines[-200:]]}
    return {"logs": ["Log file pipeline.log does not exist yet."]}

