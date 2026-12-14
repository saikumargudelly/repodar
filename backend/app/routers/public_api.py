"""
Public API v1 — documented endpoints accessible with an X-API-Key header.

All routes here are mounted under /api/v1 in main.py.
Rate limits are enforced by APIKeyMiddleware in app/middleware.py.
"""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Path
from sqlalchemy import and_, desc, func
from sqlalchemy.orm import Session
from pydantic import BaseModel

from app.database import get_db
from app.models.repository import Repository
from app.models.computed_metrics import ComputedMetric
from app.models.daily_metrics import DailyMetric

router = APIRouter(prefix="/api/v1", tags=["Public API v1"])


# ─── Shared response schemas ─────────────────────────────────────────────────

class RepoOut(BaseModel):
    repo_id: str
    owner: str
    name: str
    category: str
    description: Optional[str]
    primary_language: Optional[str]
    stars: Optional[int]
    forks: Optional[int]
    open_issues: Optional[int]
    github_url: str
    trend_score: Optional[float]
    sustainability_score: Optional[float]
    sustainability_label: Optional[str]
    repo_summary: Optional[str]

    class Config:
        from_attributes = True


class ScoreOut(BaseModel):
    repo_id: str
    date: Optional[str]
    trend_score: Optional[float]
    sustainability_score: Optional[float]
    momentum_score: Optional[float] = None
    acceleration: Optional[float]
    star_velocity_7d: Optional[float]
    star_velocity_30d: Optional[float]

    class Config:
        from_attributes = True


def _resolve_repo_by_slug(db: Session, repo_id: str) -> Optional[Repository]:
    """Lookup Repository by 'owner/name' (case-insensitive), with UUID fallback."""
    if "/" in repo_id:
        owner, name = repo_id.split("/", 1)
        return (
            db.query(Repository)
            .filter(
                func.lower(Repository.owner) == owner.strip().lower(),
                func.lower(Repository.name) == name.strip().lower(),
            )
            .first()
        )
    return db.query(Repository).filter(Repository.id == repo_id).first()


def _latest_metrics_maps(db: Session, repo_ids: list[str]) -> tuple[dict[str, ComputedMetric], dict[str, DailyMetric]]:
    """Fetch latest ComputedMetric and DailyMetric per repository UUID in two batch queries."""
    if not repo_ids:
        return {}, {}

    latest_cm_subq = (
        db.query(
            ComputedMetric.repo_id.label("repo_id"),
            func.max(ComputedMetric.date).label("max_date"),
        )
        .filter(ComputedMetric.repo_id.in_(repo_ids))
        .group_by(ComputedMetric.repo_id)
        .subquery()
    )
    cm_rows = (
        db.query(ComputedMetric)
        .join(
            latest_cm_subq,
            and_(
                ComputedMetric.repo_id == latest_cm_subq.c.repo_id,
                ComputedMetric.date == latest_cm_subq.c.max_date,
            ),
        )
        .all()
    )
    cm_map = {cm.repo_id: cm for cm in cm_rows}

    latest_dm_subq = (
        db.query(
            DailyMetric.repo_id.label("repo_id"),
            func.max(DailyMetric.captured_at).label("max_captured_at"),
        )
        .filter(DailyMetric.repo_id.in_(repo_ids))
        .group_by(DailyMetric.repo_id)
        .subquery()
    )
    dm_rows = (
        db.query(DailyMetric)
        .join(
            latest_dm_subq,
            and_(
                DailyMetric.repo_id == latest_dm_subq.c.repo_id,
                DailyMetric.captured_at == latest_dm_subq.c.max_captured_at,
            ),
        )
        .all()
    )
    dm_map = {dm.repo_id: dm for dm in dm_rows}
    return cm_map, dm_map


def _to_repo_out(
    r: Repository,
    cm: Optional[ComputedMetric],
    dm: Optional[DailyMetric],
) -> RepoOut:
    return RepoOut(
        repo_id=f"{r.owner}/{r.name}",
        owner=r.owner,
        name=r.name,
        category=r.category,
        description=r.description,
        primary_language=r.primary_language,
        stars=r.stars_snapshot,
        forks=dm.forks if dm else None,
        open_issues=dm.open_issues if dm else None,
        github_url=r.github_url,
        trend_score=cm.trend_score if cm else None,
        sustainability_score=cm.sustainability_score if cm else None,
        sustainability_label=cm.sustainability_label if cm else None,
        repo_summary=r.repo_summary,
    )


# ─── Endpoints ───────────────────────────────────────────────────────────────

@router.get(
    "/repos",
    response_model=List[RepoOut],
    summary="List tracked repositories",
    description="Returns all tracked AI/ML repositories with current metric snapshots.",
)
def list_repos(
    limit: int = Query(50, ge=1, le=200, description="Max repos to return"),
    offset: int = Query(0, ge=0),
    category: Optional[str] = Query(None, description="Filter by category slug"),
    db: Session = Depends(get_db),
):
    q = db.query(Repository).filter(Repository.is_active == True)  # noqa: E712
    if category:
        q = q.filter(Repository.category == category)
    repos = q.order_by(Repository.stars_snapshot.desc()).offset(offset).limit(limit).all()
    cm_map, dm_map = _latest_metrics_maps(db, [r.id for r in repos])
    return [_to_repo_out(r, cm_map.get(r.id), dm_map.get(r.id)) for r in repos]


@router.get(
    "/repos/{repo_id:path}",
    response_model=RepoOut,
    summary="Get a single repository",
)
def get_repo(
    repo_id: str = Path(..., description="owner/name e.g. huggingface/transformers"),
    db: Session = Depends(get_db),
):
    repo = _resolve_repo_by_slug(db, repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail=f"Repository '{repo_id}' not found.")
    cm_map, dm_map = _latest_metrics_maps(db, [repo.id])
    return _to_repo_out(repo, cm_map.get(repo.id), dm_map.get(repo.id))


@router.get(
    "/scores",
    response_model=List[ScoreOut],
    summary="Latest trend scores for all repos",
    description="Returns the most recent computed metric snapshot for every tracked repo.",
)
def list_scores(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    latest_cm_subq = (
        db.query(
            ComputedMetric.repo_id.label("repo_id"),
            func.max(ComputedMetric.date).label("max_date"),
        )
        .group_by(ComputedMetric.repo_id)
        .subquery()
    )
    rows = (
        db.query(ComputedMetric, Repository)
        .join(Repository, ComputedMetric.repo_id == Repository.id)
        .join(
            latest_cm_subq,
            and_(
                ComputedMetric.repo_id == latest_cm_subq.c.repo_id,
                ComputedMetric.date == latest_cm_subq.c.max_date,
            ),
        )
        .filter(Repository.is_active == True)  # noqa: E712
        .order_by(desc(ComputedMetric.trend_score))
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [
        ScoreOut(
            repo_id=f"{repo.owner}/{repo.name}",
            date=s.date.isoformat() if s.date else None,
            trend_score=s.trend_score,
            sustainability_score=s.sustainability_score,
            momentum_score=getattr(s, "momentum_score", None),
            acceleration=s.acceleration,
            star_velocity_7d=s.star_velocity_7d,
            star_velocity_30d=s.star_velocity_30d,
        )
        for s, repo in rows
    ]


@router.get(
    "/scores/{repo_id:path}",
    response_model=ScoreOut,
    summary="Get latest score for a repo",
)
def get_score(
    repo_id: str = Path(..., description="owner/name"),
    db: Session = Depends(get_db),
):
    repo = _resolve_repo_by_slug(db, repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail=f"Repository '{repo_id}' not found.")
    score = (
        db.query(ComputedMetric)
        .filter(ComputedMetric.repo_id == repo.id)
        .order_by(desc(ComputedMetric.date))
        .first()
    )
    if not score:
        raise HTTPException(status_code=404, detail=f"No scores found for '{repo_id}'.")
    return ScoreOut(
        repo_id=f"{repo.owner}/{repo.name}",
        date=score.date.isoformat() if score.date else None,
        trend_score=score.trend_score,
        sustainability_score=score.sustainability_score,
        momentum_score=getattr(score, "momentum_score", None),
        acceleration=score.acceleration,
        star_velocity_7d=score.star_velocity_7d,
        star_velocity_30d=score.star_velocity_30d,
    )
