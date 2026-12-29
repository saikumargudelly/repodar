import os
import asyncio
import logging
from datetime import datetime, date, timezone, timedelta
from typing import Optional, List

import aiohttp
from fastapi import APIRouter, Depends, HTTPException, Query, Path, Request
from slowapi import Limiter
from sqlalchemy import func, or_, and_
from sqlalchemy.orm import Session
from pydantic import BaseModel
from dotenv import load_dotenv

from app.database import get_db
from app.models import Repository, ComputedMetric, DailyMetric
from app.utils.rate_limit import get_client_ip

load_dotenv()

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/repos", tags=["Repositories"])
limiter = Limiter(key_func=get_client_ip)


# ─── Response schemas ────────────────────────────────────────────────────────

class RepoSummary(BaseModel):
    id: str
    owner: str
    name: str
    category: str
    categories: Optional[List[str]] = None
    description: Optional[str]
    github_url: str
    primary_language: Optional[str]
    age_days: int

    # Latest computed scores (nullable if not yet scored)
    trend_score: Optional[float] = None
    sustainability_score: Optional[float] = None
    sustainability_label: Optional[str] = None
    star_velocity_7d: Optional[float] = None
    acceleration: Optional[float] = None

    class Config:
        from_attributes = True


class RepoDetail(RepoSummary):
    star_velocity_30d: Optional[float] = None
    contributor_growth_rate: Optional[float] = None
    fork_to_star_ratio: Optional[float] = None
    issue_close_rate: Optional[float] = None
    explanation: Optional[str] = None
    # AI-generated plain-English summary (3 sentences)
    repo_summary: Optional[str] = None
    repo_summary_generated_at: Optional[str] = None


# ─── Endpoints ───────────────────────────────────────────────────────────────

from typing import TypeVar, Generic

T = TypeVar("T")

class PaginatedResponse(BaseModel, Generic[T]):
    items: List[T]
    total: int
    page: int
    per_page: int
    total_pages: int

from fastapi_cache.decorator import cache

@router.get("", response_model=PaginatedResponse[RepoSummary])
@cache(expire=300, namespace="repo")
def list_repos(
    category: Optional[str] = Query(None, description="Filter by ecosystem category"),
    sort_by: str = Query("trend_score", description="trend_score | sustainability_score | stars"),
    page: int = Query(1, ge=1),
    per_page: int = Query(50, le=200),
    db: Session = Depends(get_db),
):
    """List all repos with their latest computed scores."""
    from datetime import date
    today = date.today()

    from sqlalchemy import func, and_

    count_query = db.query(Repository)
    if category:
        count_query = count_query.filter(Repository.category == category)
    total_count = count_query.count()

    latest_date = db.query(func.max(ComputedMetric.date)).scalar()

    query = (
        db.query(Repository, ComputedMetric)
        .outerjoin(ComputedMetric, and_(
            Repository.id == ComputedMetric.repo_id,
            ComputedMetric.date == latest_date
        ))
    )

    if category:
        query = query.filter(Repository.category == category)

    if sort_by == "trend_score":
        query = query.order_by(ComputedMetric.trend_score.desc().nullslast())
    elif sort_by == "sustainability_score":
        query = query.order_by(ComputedMetric.sustainability_score.desc().nullslast())

    offset = (page - 1) * per_page
    db_results = query.offset(offset).limit(per_page).all()

    results = []
    for repo, latest_cm in db_results:
        summary = RepoSummary(
            id=repo.id,
            owner=repo.owner,
            name=repo.name,
            category=repo.category,
            description=repo.description,
            github_url=repo.github_url,
            primary_language=repo.primary_language,
            age_days=repo.age_days,
            trend_score=latest_cm.trend_score if latest_cm else None,
            sustainability_score=latest_cm.sustainability_score if latest_cm else None,
            sustainability_label=latest_cm.sustainability_label if latest_cm else None,
            star_velocity_7d=latest_cm.star_velocity_7d if latest_cm else None,
            acceleration=latest_cm.acceleration if latest_cm else None,
        )
        results.append(summary)

    total_pages = (total_count + per_page - 1) // per_page
    return PaginatedResponse(
        items=results,
        total=total_count,
        page=page,
        per_page=per_page,
        total_pages=total_pages
    )


# ─── Comparison ──────────────────────────────────────────────────────────────

class CompareEntry(BaseModel):
    repo_id: str
    owner: str
    name: str
    description: Optional[str]
    github_url: str
    primary_language: Optional[str]
    current_stars: int
    current_forks: int
    age_days: int
    trend_score: Optional[float] = None
    sustainability_score: Optional[float] = None
    sustainability_label: Optional[str] = None
    star_velocity_7d: Optional[float] = None
    acceleration: Optional[float] = None
    contributor_growth_rate: Optional[float] = None
    fork_to_star_ratio: Optional[float] = None
    issue_close_rate: Optional[float] = None
    is_tracked: bool = False


_GH_HEADERS = {
    "Authorization": f"Bearer {os.getenv('GITHUB_TOKEN', '')}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


@router.get("/compare", response_model=List[CompareEntry])
@cache(expire=300, namespace="repo")
async def compare_repos(
    ids: str = Query(..., description="Comma-separated repo IDs: owner/name,owner2/name2 (max 5)"),
    db: Session = Depends(get_db),
):
    repo_ids = [i.strip() for i in ids.split(",") if "/" in i.strip()][:5]
    if not repo_ids:
        raise HTTPException(status_code=422, detail="Provide at least one valid owner/name id")

    repo_tuples = [repo_id.split("/", 1) for repo_id in repo_ids]
    results: list[CompareEntry] = []

    def _fetch_tracked_repos():
        conds = [
            and_(
                func.lower(Repository.owner) == o.lower(),
                func.lower(Repository.name) == n.lower()
            )
            for o, n in repo_tuples
        ]
        repos = db.query(Repository).filter(or_(*conds)).all()
        repo_map = {f"{r.owner.lower()}/{r.name.lower()}": r for r in repos}
        tracked_ids = [r.id for r in repos]
        
        latest_date = db.query(func.max(ComputedMetric.date)).scalar()
        cms = db.query(ComputedMetric).filter(ComputedMetric.repo_id.in_(tracked_ids), ComputedMetric.date == latest_date).all() if latest_date and tracked_ids else []
        cm_map = {cm.repo_id: cm for cm in cms}

        latest_dm_subq = db.query(DailyMetric.repo_id, func.max(DailyMetric.captured_at).label("max_captured")).filter(DailyMetric.repo_id.in_(tracked_ids)).group_by(DailyMetric.repo_id).subquery()
        dms = db.query(DailyMetric).filter(DailyMetric.repo_id.in_(tracked_ids)).join(latest_dm_subq, (DailyMetric.repo_id == latest_dm_subq.c.repo_id) & (DailyMetric.captured_at == latest_dm_subq.c.max_captured)).all() if tracked_ids else []
        dm_map = {dm.repo_id: dm for dm in dms}
        
        return repo_map, cm_map, dm_map

    repo_map, cm_map, dm_map = await asyncio.to_thread(_fetch_tracked_repos)

    async with aiohttp.ClientSession() as session:
        for repo_id in repo_ids:
            owner, name = repo_id.split("/", 1)
            key = f"{owner.lower()}/{name.lower()}"
            repo = repo_map.get(key)
            if repo:
                cm = cm_map.get(repo.id)
                dm = dm_map.get(repo.id)
                results.append(CompareEntry(
                    repo_id=repo_id, owner=owner, name=name,
                    description=repo.description, github_url=repo.github_url,
                    primary_language=repo.primary_language,
                    current_stars=dm.stars if dm else (repo.stars_snapshot or 0),
                    current_forks=dm.forks if dm else 0,
                    age_days=repo.age_days,
                    trend_score=cm.trend_score if cm else None,
                    sustainability_score=cm.sustainability_score if cm else None,
                    sustainability_label=cm.sustainability_label if cm else None,
                    star_velocity_7d=cm.star_velocity_7d if cm else None,
                    acceleration=cm.acceleration if cm else None,
                    contributor_growth_rate=cm.contributor_growth_rate if cm else None,
                    fork_to_star_ratio=cm.fork_to_star_ratio if cm else None,
                    issue_close_rate=cm.issue_close_rate if cm else None,
                    is_tracked=True,
                ))
                continue

            async with session.get(f"https://api.github.com/repos/{repo_id}", headers=_GH_HEADERS, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200: continue
                data = await resp.json()
            age = (datetime.now(timezone.utc) - datetime.fromisoformat(data["created_at"].replace("Z", "+00:00"))).days
            results.append(CompareEntry(
                repo_id=repo_id, owner=owner, name=name, description=data.get("description"),
                github_url=data.get("html_url", f"https://github.com/{repo_id}"),
                primary_language=data.get("language"), current_stars=data.get("stargazers_count", 0),
                current_forks=data.get("forks_count", 0), age_days=age, is_tracked=False
            ))
    return results


# ─── Compare: Star History Overlay ───────────────────────────────────────────

class RepoHistoryPoint(BaseModel):
    date: str
    stars: int
    daily_star_delta: int

class RepoHistory(BaseModel):
    repo_id: str
    owner: str
    name: str
    history: List[RepoHistoryPoint]

@router.get("/compare/history", response_model=List[RepoHistory])
@cache(expire=300, namespace="repo")
async def compare_history(
    ids: str = Query(..., description="Comma-separated repo IDs: owner/name,owner2/name2 (max 5)"),
    days: int = Query(30, description="Number of days of history", le=365),
    db: Session = Depends(get_db),
):
    from collections import defaultdict
    repo_ids = [i.strip() for i in ids.split(",") if "/" in i.strip()][:5]
    repo_tuples = [repo_id.split("/", 1) for repo_id in repo_ids]
    since = datetime.now(timezone.utc) - timedelta(days=days)

    def _fetch_history_data():
        conds = [and_(func.lower(Repository.owner) == o.lower(), func.lower(Repository.name) == n.lower()) for o, n in repo_tuples]
        repos = db.query(Repository).filter(or_(*conds)).all()
        repo_by_key = {f"{r.owner.lower()}/{r.name.lower()}": r for r in repos}
        repo_db_ids = [r.id for r in repos]
        daily_metrics = db.query(DailyMetric).filter(DailyMetric.repo_id.in_(repo_db_ids), DailyMetric.captured_at >= since).order_by(DailyMetric.captured_at.asc()).all() if repo_db_ids else []
        metrics_by_repo = defaultdict(list)
        for dm in daily_metrics: metrics_by_repo[dm.repo_id].append(dm)
        
        results = []
        for repo_id in repo_ids:
            owner, name = repo_id.split("/", 1)
            repo = repo_by_key.get(f"{owner.lower()}/{name.lower()}")
            history = [RepoHistoryPoint(date=dm.captured_at.strftime("%Y-%m-%d"), stars=dm.stars, daily_star_delta=dm.daily_star_delta) for dm in metrics_by_repo.get(repo.id, [])] if repo else []
            results.append(RepoHistory(repo_id=repo_id, owner=owner, name=name, history=history))
        return results

    return await asyncio.to_thread(_fetch_history_data)


# ─── Deep Summary ───────────────────────────────────────────────────────────

class ContributorInfo(BaseModel):
    login: str
    avatar_url: str
    contributions: int
    profile_url: str

class DeepSummaryResponse(BaseModel):
    repo_id: str
    owner: str
    name: str
    what: str
    why: str
    how: str
    tech_stack: List[str]
    use_cases: List[str]
    contributors: List[ContributorInfo]
    languages: dict
    generated_at: str

@router.get("/{owner}/{name}/deep-summary", response_model=DeepSummaryResponse)
async def get_deep_summary(
    owner: str = Path(..., pattern=r"^[A-Za-z0-9_.-]+$"),
    name: str = Path(..., pattern=r"^[A-Za-z0-9_.-]+$"),
    db: Session = Depends(get_db)
):
    """
    Returns a rich structured analysis of a repo: what/why/how, tech stack,
    use cases, top contributors, and language breakdown. Checks DB first,
    using repo_contributors and stored metrics before fallback.
    """
    repo_id = f"{owner}/{name}"

    # Try loading from cache first (only successful runs are cached)
    from fastapi_cache import FastAPICache
    from app.models.repo_contributor import RepoContributor
    cache_backend = FastAPICache.get_backend()
    cache_key = f"repo:{owner}:{name}:deep-summary"
    if cache_backend:
        try:
            cached_val = await cache_backend.get(cache_key)
            if cached_val:
                import json as _json
                parsed = _json.loads(cached_val)
                return DeepSummaryResponse(**parsed)
        except Exception as cache_err:
            logger.warning(f"Failed to read deep-summary cache: {cache_err}")

    # Get basic repo info from DB
    repo = await asyncio.to_thread(
        db.query(Repository)
        .filter(
            func.lower(Repository.owner) == owner.lower(),
            func.lower(Repository.name) == name.lower()
        )
        .first
    )
    description = repo.description if repo else None
    primary_language = repo.primary_language if repo else None
    topics_str = repo.topics if repo else None

    # Get latest computed metrics context if available
    cm = None
    if repo:
        cm = await asyncio.to_thread(
            db.query(ComputedMetric)
            .filter_by(repo_id=repo.id)
            .order_by(ComputedMetric.date.desc())
            .first
        )
    trend_score = cm.trend_score if cm else 0.0
    star_velocity_7d = cm.star_velocity_7d if cm else 0.0
    acceleration = cm.acceleration if cm else 0.0
    sustainability_score = cm.sustainability_score if cm else 0.0
    sustainability_label = cm.sustainability_label if cm else "YELLOW"

    # Get latest daily metrics context if available
    latest_dm = None
    if repo:
        latest_dm = await asyncio.to_thread(
            db.query(DailyMetric)
            .filter_by(repo_id=repo.id)
            .order_by(DailyMetric.captured_at.desc())
            .first
        )

    # Check DB for existing contributors
    db_contribs = []
    if repo:
        db_contribs = await asyncio.to_thread(
            db.query(RepoContributor)
            .filter_by(repo_id=repo.id)
            .order_by(RepoContributor.contributions.desc())
            .limit(10)
            .all
        )

    contributors: list[ContributorInfo] = []
    if db_contribs:
        for c in db_contribs:
            contributors.append(ContributorInfo(
                login=c.login,
                avatar_url=c.avatar_url or "",
                contributions=c.contributions,
                profile_url=f"https://github.com/{c.login}",
            ))

    languages_data = None
    readme_raw = ""

    async with aiohttp.ClientSession() as session:
        headers = _GH_HEADERS.copy()

        async def _fetch(url: str, accept: str = "application/vnd.github+json"):
            h = {**headers, "Accept": accept}
            try:
                async with session.get(url, headers=h, timeout=aiohttp.ClientTimeout(total=10)) as r:
                    if r.status == 200:
                        return await r.json()
                    return None
            except Exception:
                return None

        async def _fetch_text(url: str):
            try:
                async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as r:
                    if r.status == 200:
                        return await r.text()
                    return ""
            except Exception:
                return ""

        # Fetch missing elements concurrently
        tasks = []
        languages_task = asyncio.create_task(_fetch(f"https://api.github.com/repos/{repo_id}/languages"))
        tasks.append(languages_task)

        contrib_task = None
        if not contributors:
            contrib_task = asyncio.create_task(_fetch(
                f"https://api.github.com/repos/{repo_id}/contributors?per_page=10&anon=false"
            ))
            tasks.append(contrib_task)

        readme_task = asyncio.create_task(_fetch_text(f"https://api.github.com/repos/{repo_id}/readme"))
        tasks.append(readme_task)

        repo_info_task = None
        if not repo:
            repo_info_task = asyncio.create_task(_fetch(f"https://api.github.com/repos/{repo_id}"))
            tasks.append(repo_info_task)

        await asyncio.gather(*tasks)
        languages_data = await languages_task
        readme_raw = await readme_task
        if contrib_task:
            contrib_data = await contrib_task
            if isinstance(contrib_data, list):
                for c in contrib_data[:10]:
                    if isinstance(c, dict) and c.get("type") == "User":
                        contributors.append(ContributorInfo(
                            login=c.get("login", ""),
                            avatar_url=c.get("avatar_url", ""),
                            contributions=c.get("contributions", 0),
                            profile_url=c.get("html_url", f"https://github.com/{c.get('login', '')}"),
                        ))

        if repo_info_task:
            gh_repo = await repo_info_task
            if gh_repo:
                description = description or gh_repo.get("description")
                primary_language = primary_language or gh_repo.get("language")
                if not topics_str:
                    topics_list = gh_repo.get("topics", [])
                    topics_str = ", ".join(topics_list) if topics_list else None

    languages = languages_data or {}
    # Decode README (GitHub returns base64-encoded content in JSON)
    readme_text = ""
    try:
        import json as _json
        readme_json = _json.loads(readme_raw) if readme_raw else {}
        if readme_json.get("encoding") == "base64":
            import base64
            readme_text = base64.b64decode(readme_json["content"]).decode("utf-8", errors="ignore")
        else:
            readme_text = readme_json.get("content", "")
    except Exception:
        readme_text = ""

    # Parse topics
    github_topics: list = []
    if topics_str:
        if isinstance(topics_str, list):
            github_topics = topics_str
            topics_str = ", ".join(topics_str)
        else:
            try:
                import json as _j
                parsed = _j.loads(topics_str)
                github_topics = parsed if isinstance(parsed, list) else []
            except Exception:
                github_topics = [t.strip() for t in topics_str.split(",") if t.strip()]

    # Generate deep summary via LLM
    from app.services.explanation import generate_deep_summary, LLMPipelineError
    try:
        analysis = await generate_deep_summary(
            owner=owner,
            repo_name=name,
            description=description,
            language=primary_language,
            topics=topics_str,
            github_topics=github_topics,
            languages=languages,
            readme=readme_text,
            trend_score=trend_score,
            star_velocity_7d=star_velocity_7d,
            acceleration=acceleration,
            sustainability_score=sustainability_score,
            sustainability_label=sustainability_label,
            stars=latest_dm.stars if latest_dm else (repo.stars_snapshot if repo else 0),
            forks=latest_dm.forks if latest_dm else 0,
            contributors_count=len(contributors) if contributors else (latest_dm.contributors if latest_dm else 0),
            commit_activity=repo.commit_activity_json if repo else None,
            ecosystem_context=repo.ecosystem_data_json if repo else None,
        )
    except Exception as e:
        logger.warning(f"AI deep summary error for {owner}/{name}: {e}. Using deterministic fallback.")
        lang_str = primary_language or "Software"
        analysis = {
            "what": description or f"{owner}/{name} is an open-source {lang_str} project.",
            "why": f"Open-source tooling and libraries within the {lang_str} developer community.",
            "how": f"Built with {lang_str} with modular design for extensible integrations.",
            "tech_stack": list(languages.keys())[:5] if languages else ([primary_language] if primary_language else ["Python"]),
            "use_cases": [
                f"{lang_str} application development",
                f"Integrating {name} workflows into modern pipelines",
                "Community-driven developer tooling",
            ],
        }

    response_data = DeepSummaryResponse(
        repo_id=repo_id,
        owner=owner,
        name=name,
        what=analysis.get("what", ""),
        why=analysis.get("why", ""),
        how=analysis.get("how", ""),
        tech_stack=analysis.get("tech_stack", []),
        use_cases=analysis.get("use_cases", []),
        contributors=contributors,
        languages=languages,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )

    # Save only successful analysis response to cache
    if cache_backend:
        try:
            import json as _json
            serializable = response_data.model_dump() if hasattr(response_data, "model_dump") else response_data
            await cache_backend.set(cache_key, _json.dumps(serializable), expire=900)
        except Exception as cache_err:
            logger.warning(f"Failed to write deep-summary cache: {cache_err}")

    return response_data


# ─── Repo Detail (must be last — uses :path which matches anything) ───────────

@router.get("/{repo_id:path}", response_model=RepoDetail)
@cache(expire=300, namespace="repo")
async def get_repo(repo_id: str, db: Session = Depends(get_db)):
    """Get full repo detail. Checks DB first; falls back to live GitHub API for untracked repos."""
    # Try by UUID id first
    repo = await asyncio.to_thread(db.query(Repository).filter_by(id=repo_id).first)

    # Try by owner/name (frontend navigates via /repo/owner/name, but DB id is a UUID)
    if not repo and "/" in repo_id:
        parts = repo_id.split("/", 1)
        repo = await asyncio.to_thread(db.query(Repository).filter_by(owner=parts[0], name=parts[1]).first)

    if repo:
        def _get_latest_cm():
            return (
                db.query(ComputedMetric)
                .filter_by(repo_id=repo.id)
                .order_by(ComputedMetric.date.desc())
                .first()
            )
        latest_cm = await asyncio.to_thread(_get_latest_cm)
        return RepoDetail(
            id=repo.id,
            owner=repo.owner,
            name=repo.name,
            category=repo.category,
            description=repo.description,
            github_url=repo.github_url,
            primary_language=repo.primary_language,
            age_days=repo.age_days,
            trend_score=latest_cm.trend_score if latest_cm else None,
            sustainability_score=latest_cm.sustainability_score if latest_cm else None,
            sustainability_label=latest_cm.sustainability_label if latest_cm else None,
            star_velocity_7d=latest_cm.star_velocity_7d if latest_cm else None,
            star_velocity_30d=latest_cm.star_velocity_30d if latest_cm else None,
            acceleration=latest_cm.acceleration if latest_cm else None,
            contributor_growth_rate=latest_cm.contributor_growth_rate if latest_cm else None,
            fork_to_star_ratio=latest_cm.fork_to_star_ratio if latest_cm else None,
            issue_close_rate=latest_cm.issue_close_rate if latest_cm else None,
            explanation=latest_cm.explanation if latest_cm else None,
            repo_summary=repo.repo_summary,
            repo_summary_generated_at=repo.repo_summary_generated_at.isoformat() if repo.repo_summary_generated_at else None,
        )

    # Not in DB — try fetching live from GitHub (for repos found via search but not yet tracked)
    if "/" not in repo_id:
        raise HTTPException(status_code=404, detail="Repository not found")

    # Release database connection early before making external network calls
    db.close()

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"https://api.github.com/repos/{repo_id}",
                headers=_GH_HEADERS,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    raise HTTPException(status_code=404, detail="Repository not found")
                gh = await resp.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"GitHub API error: {e}")

    owner, name = repo_id.split("/", 1)
    try:
        age = (
            datetime.now(timezone.utc)
            - datetime.fromisoformat(gh["created_at"].replace("Z", "+00:00"))
        ).days
    except Exception:
        age = 0

    return RepoDetail(
        id=repo_id,
        owner=owner,
        name=name,
        category="untracked",
        description=gh.get("description"),
        github_url=gh.get("html_url", f"https://github.com/{repo_id}"),
        primary_language=gh.get("language"),
        age_days=age,
        trend_score=None,
        sustainability_score=None,
        sustainability_label=None,
        star_velocity_7d=None,
        star_velocity_30d=None,
        acceleration=None,
        contributor_growth_rate=None,
        fork_to_star_ratio=None,
        issue_close_rate=None,
        explanation=None,
        repo_summary=None,
        repo_summary_generated_at=None,
    )


# ─── Delta-run: on-demand full fetch + score for an untracked repo ────────────

def _get_existing_repo(owner: str, name: str) -> Optional[dict]:
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        repo = db.query(Repository).filter(
            func.lower(Repository.owner) == owner.lower(),
            func.lower(Repository.name) == name.lower()
        ).first()
        if repo:
            return {
                "id": repo.id,
                "owner": repo.owner,
                "name": repo.name,
                "category": repo.category,
                "description": repo.description,
                "github_url": repo.github_url,
                "primary_language": repo.primary_language,
                "age_days": repo.age_days,
                "topics": repo.topics,
                "stars_snapshot": repo.stars_snapshot,
                "last_fetched_at": repo.last_fetched_at,
                "repo_summary": repo.repo_summary,
                "repo_summary_generated_at": repo.repo_summary_generated_at,
            }
        return None
    finally:
        db.close()

def _upsert_repo_record(owner: str, name: str, inferred_category: str, gh_data: dict, now: datetime) -> dict:
    import uuid as _uuid
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        repo = db.query(Repository).filter(
            func.lower(Repository.owner) == owner.lower(),
            func.lower(Repository.name) == name.lower()
        ).first()

        from app.services.ingestion import _parse_github_created_at
        gh_created_at = _parse_github_created_at(gh_data.get("created_at"))
        age_days = max((now - gh_created_at).days, 0) if gh_created_at else None

        topics_list = gh_data.get("topics", [])

        if not repo:
            repo = Repository(
                id=str(_uuid.uuid4()),
                owner=owner,
                name=name,
                category=inferred_category,
                description=(gh_data.get("description") or "")[:500],
                github_url=gh_data.get("html_url", f"https://github.com/{owner}/{name}"),
                primary_language=gh_data.get("language"),
                source="on_demand",
                is_active=True,
                github_created_at=gh_created_at,
                age_days=age_days if age_days is not None else 0,
                discovered_at=now,
                last_seen_trending=now,
            )
            if topics_list:
                repo.topics = topics_list
            db.add(repo)
            db.flush()
        else:
            if gh_created_at is not None:
                repo.github_created_at = gh_created_at
                repo.age_days = age_days if age_days is not None else repo.age_days
            repo.is_active = True
            repo.last_seen_trending = now
            if gh_data.get("language") and not repo.primary_language:
                repo.primary_language = gh_data["language"]

        db.commit()
        return {
            "id": repo.id,
            "owner": repo.owner,
            "name": repo.name,
            "category": repo.category,
            "description": repo.description,
            "github_url": repo.github_url,
            "primary_language": repo.primary_language,
            "age_days": repo.age_days,
            "topics": repo.topics,
            "stars_snapshot": repo.stars_snapshot,
            "last_fetched_at": repo.last_fetched_at,
            "repo_summary": repo.repo_summary,
            "repo_summary_generated_at": repo.repo_summary_generated_at,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

def _persist_delta_run_metrics(repo_id: str, m: dict, age_days: int, today: date, now: datetime, today_start: datetime, today_end: datetime) -> dict:
    from app.database import SessionLocal
    from app.models import DailyMetric, ComputedMetric as CM
    db = SessionLocal()
    try:
        repo = db.query(Repository).filter_by(id=repo_id).first()
        if not repo:
            raise ValueError("Repo not found for metric persistence")

        stars = m.get("stars", 0)
        forks = m.get("forks", 0)
        watchers = m.get("watchers", 0)
        open_issues = m.get("open_issues", 0)
        contributors = m.get("contributors", 0)
        merged_prs = m.get("merged_prs", 0)
        releases = m.get("releases", 0)
        commit_count = m.get("commit_count", 0)
        lang_breakdown = m.get("language_breakdown", {})

        if m.get("primary_language"):
            repo.primary_language = m["primary_language"]
        if m.get("topics"):
            repo.topics = m["topics"]
        repo.stars_snapshot = stars
        repo.last_fetched_at = now

        # DailyMetric
        existing_dm = db.query(DailyMetric).filter(
            DailyMetric.repo_id == repo.id,
            DailyMetric.captured_at >= today_start,
            DailyMetric.captured_at < today_end,
        ).first()

        prev_dm = (
            db.query(DailyMetric)
            .filter(DailyMetric.repo_id == repo.id, DailyMetric.captured_at < today_start)
            .order_by(DailyMetric.captured_at.desc())
            .first()
        )
        daily_star_delta = max(stars - (prev_dm.stars if prev_dm else stars), 0)

        if existing_dm:
            existing_dm.captured_at = now
            existing_dm.stars = stars
            existing_dm.forks = forks
            existing_dm.watchers = watchers
            existing_dm.contributors = contributors
            existing_dm.open_issues = open_issues
            existing_dm.merged_prs = merged_prs
            existing_dm.releases = releases
            existing_dm.commit_count = commit_count
            existing_dm.daily_star_delta = daily_star_delta
            existing_dm.language_breakdown = lang_breakdown
        else:
            new_dm = DailyMetric(
                repo_id=repo.id,
                captured_at=now,
                stars=stars,
                forks=forks,
                watchers=watchers,
                contributors=contributors,
                open_issues=open_issues,
                open_prs=m.get("open_prs", 0),
                merged_prs=merged_prs,
                releases=releases,
                commit_count=commit_count,
                daily_star_delta=daily_star_delta,
                daily_fork_delta=0,
                daily_pr_delta=0,
                daily_commit_delta=0,
                language_breakdown=lang_breakdown,
            )
            db.add(new_dm)

        # ComputedMetric
        star_velocity_7d = float(daily_star_delta)
        fork_to_star_ratio = round(forks / max(stars, 1), 4)
        issue_ratio = open_issues / max(stars, 1)

        fork_norm    = min(1.0, fork_to_star_ratio / 0.20)
        issue_norm   = max(0.0, 1.0 - min(issue_ratio, 1.0))
        age_norm     = min(1.0, age_days / 730.0)
        release_norm = min(1.0, releases / 20.0)
        contrib_norm = min(1.0, contributors / 100.0)

        sustain_score = (
            0.30 * fork_norm + 0.20 * issue_norm +
            0.20 * age_norm + 0.15 * release_norm + 0.15 * contrib_norm
        )
        sustain_label = (
            "GREEN" if sustain_score >= 0.60 else
            "YELLOW" if sustain_score >= 0.30 else
            "RED"
        )

        vel_daily = max(stars / max(age_days, 1), 0.0)
        trend_score = round(min(1.0, vel_daily / 50.0), 6)

        existing_cm = db.query(CM).filter_by(repo_id=repo.id, date=today).first()
        if existing_cm:
            existing_cm.trend_score = trend_score
            existing_cm.sustainability_score = round(sustain_score, 4)
            existing_cm.sustainability_label = sustain_label
            existing_cm.star_velocity_7d = star_velocity_7d
            existing_cm.star_velocity_30d = star_velocity_7d
            existing_cm.acceleration = 0.0
            existing_cm.fork_to_star_ratio = fork_to_star_ratio
            existing_cm.contributor_growth_rate = 0.0
            existing_cm.issue_close_rate = 0.0
        else:
            db.add(CM(
                repo_id=repo.id,
                date=today,
                trend_score=trend_score,
                sustainability_score=round(sustain_score, 4),
                sustainability_label=sustain_label,
                star_velocity_7d=star_velocity_7d,
                star_velocity_30d=star_velocity_7d,
                acceleration=0.0,
                fork_to_star_ratio=fork_to_star_ratio,
                contributor_growth_rate=0.0,
                issue_close_rate=0.0,
            ))

        db.commit()

        return {
            "id": repo.id,
            "owner": repo.owner,
            "name": repo.name,
            "category": repo.category,
            "description": repo.description,
            "github_url": repo.github_url,
            "primary_language": repo.primary_language,
            "age_days": repo.age_days,
            "trend_score": trend_score,
            "sustainability_score": round(sustain_score, 4),
            "sustainability_label": sustain_label,
            "star_velocity_7d": star_velocity_7d,
            "star_velocity_30d": star_velocity_7d,
            "acceleration": 0.0,
            "contributor_growth_rate": 0.0,
            "fork_to_star_ratio": fork_to_star_ratio,
            "issue_close_rate": 0.0,
            "repo_summary": repo.repo_summary,
            "repo_summary_generated_at": repo.repo_summary_generated_at,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

@router.post("/{owner}/{name}/delta-run", response_model=RepoDetail)
@limiter.limit("5/hour")
async def delta_run_repo(
    request: Request,
    owner: str,
    name: str,
    db: Session = Depends(get_db),
):
    """
    On-demand delta fetch for a repo not yet tracked in the DB.
    Splits database transactions and async network calls to avoid holding connection pool resources.
    """
    from app.services.github_client import fetch_repo_metrics
    import uuid as _uuid

    # Release the FastAPI-injected DB dependency session immediately so it doesn't hold a connection
    db.close()

    repo_id = f"{owner}/{name}"
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    today = datetime.now(timezone.utc).date()
    today_start = datetime.combine(today, datetime.min.time())
    today_end   = datetime.combine(today, datetime.max.time())

    # Check if repo exists in DB (offloaded to thread)
    repo = await asyncio.to_thread(_get_existing_repo, owner, name)

    # Fetch basic repo info from GitHub (async REST call, no DB connection held)
    try:
        async with aiohttp.ClientSession() as sess:
            async with sess.get(
                f"https://api.github.com/repos/{repo_id}",
                headers=_GH_HEADERS,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    raise HTTPException(status_code=404, detail=f"GitHub repo {repo_id} not found")
                gh_data = await resp.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"GitHub API error: {e}")

    # Infer category from topics/description
    from app.services.ecosystem import EcosystemClassifier
    inferred_category, _ = EcosystemClassifier.infer_category({
        "topics": gh_data.get("topics", []),
        "description": gh_data.get("description") or "",
        "primary_language": gh_data.get("language")
    })

    # Save basic repo record (short-lived transaction)
    repo_data = await asyncio.to_thread(_upsert_repo_record, owner, name, inferred_category, gh_data, now)

    # Fetch live GitHub metrics (async call, no DB connection held)
    metrics_list = await fetch_repo_metrics([{"id": repo_data["id"], "owner": owner, "name": name}])
    if not metrics_list:
        raise HTTPException(status_code=502, detail="GitHub metric fetch returned no data")
    m = metrics_list[0]

    # Save metrics and score (short-lived transaction)
    res = await asyncio.to_thread(
        _persist_delta_run_metrics,
        repo_data["id"],
        m,
        repo_data["age_days"],
        today,
        now,
        today_start,
        today_end
    )

    return RepoDetail(
        id=res["id"],
        owner=res["owner"],
        name=res["name"],
        category=res["category"],
        description=res["description"],
        github_url=res["github_url"],
        primary_language=res["primary_language"],
        age_days=res["age_days"],
        trend_score=res["trend_score"],
        sustainability_score=res["sustainability_score"],
        sustainability_label=res["sustainability_label"],
        star_velocity_7d=res["star_velocity_7d"],
        star_velocity_30d=res["star_velocity_30d"],
        acceleration=res["acceleration"],
        contributor_growth_rate=res["contributor_growth_rate"],
        fork_to_star_ratio=res["fork_to_star_ratio"],
        issue_close_rate=res["issue_close_rate"],
        explanation=None,
        repo_summary=res["repo_summary"],
        repo_summary_generated_at=res["repo_summary_generated_at"].isoformat() if res["repo_summary_generated_at"] else None,
    )

