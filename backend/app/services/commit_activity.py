"""
Commit activity fetcher — stores weekly commit counts (52-week) per repo.
Uses GitHub's /repos/{owner}/{repo}/stats/commit_activity endpoint.
"""
import asyncio
import json
import logging
import os
from datetime import datetime, timezone, timedelta, date

import aiohttp

logger = logging.getLogger(__name__)

_GH_HEADERS = {
    "Authorization": f"Bearer {os.getenv('GITHUB_TOKEN', '')}",
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def fetch_commit_activity(
    session: aiohttp.ClientSession, owner: str, name: str
) -> list[dict] | None:
    """
    Fetches /repos/{owner}/{name}/stats/commit_activity.
    Returns list of {date: "YYYY-MM-DD", count: int} for 52 weeks, or None on failure.
    GitHub may return 202 Accepted while computing stats — we handle that gracefully.
    """
    try:
        async with session.get(
            f"https://api.github.com/repos/{owner}/{name}/stats/commit_activity",
            headers=_GH_HEADERS,
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status == 202:
                # GitHub is computing stats — skip for now, will be ready next run
                return None
            if resp.status != 200:
                return None
            weekly_data = await resp.json()
            if not isinstance(weekly_data, list):
                return None

            daily_points: list[dict] = []
            for week in weekly_data:
                week_start = datetime.utcfromtimestamp(week["week"])
                days = week.get("days", [0] * 7)
                for day_offset, count in enumerate(days):
                    d = (week_start + timedelta(days=day_offset)).date()
                    daily_points.append({"date": d.isoformat(), "count": count})

            return daily_points
    except Exception as e:
        logger.debug(f"Commit activity fetch failed for {owner}/{name}: {e}")
        return None


async def run_commit_activity_pipeline(top_n: int = 100) -> dict:
    """
    Fetch and store commit activity JSON for top-N repos.
    Updates Repository.commit_activity_json and commit_activity_updated_at.
    Skips repositories updated in the last 20 hours.
    """
    from app.database import PipelineSessionLocal as SessionLocal
    from app.models import Repository, ComputedMetric
    from datetime import date as date_type

    db = SessionLocal()
    repos_to_fetch = []
    skipped = 0

    try:
        today = date_type.today()
        cutoff = _utcnow() - timedelta(hours=20)
        top = (
            db.query(ComputedMetric, Repository)
            .join(Repository, Repository.id == ComputedMetric.repo_id)
            .filter(ComputedMetric.date == today, Repository.is_active == True)
            .order_by(ComputedMetric.trend_score.desc())
            .limit(top_n)
            .all()
        )
        for cm, repo in top:
            if repo.commit_activity_updated_at and repo.commit_activity_updated_at >= cutoff:
                skipped += 1
                continue
            repos_to_fetch.append({
                "id": repo.id,
                "owner": repo.owner,
                "name": repo.name
            })
    except Exception as e:
        logger.error(f"Commit activity pipeline query failed: {e}")
        return {"updated": 0, "skipped": 0, "error": str(e)}
    finally:
        db.close()

    if not repos_to_fetch:
        return {"updated": 0, "skipped": skipped}

    # Fetch commit activity concurrently with bounded concurrency
    all_commit_data = {}
    sem = asyncio.Semaphore(10)
    async with aiohttp.ClientSession() as session:
        async def _fetch(r):
            async with sem:
                res = await fetch_commit_activity(session, r["owner"], r["name"])
                return r["id"], res

        tasks = [_fetch(r) for r in repos_to_fetch]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for res in results:
            if isinstance(res, tuple) and res[1] is not None:
                all_commit_data[res[0]] = res[1]

    if not all_commit_data:
        return {"updated": 0, "skipped": skipped}

    # Save to database in a new short-lived session
    db = SessionLocal()
    updated = 0
    try:
        now = _utcnow()
        for repo_id, daily_points in all_commit_data.items():
            repo = db.query(Repository).filter_by(id=repo_id).first()
            if repo:
                repo.commit_activity_json = json.dumps(daily_points)
                repo.commit_activity_updated_at = now
                updated += 1
        db.commit()
        logger.info(f"Commit activity pipeline: {updated} repos updated")
        return {"updated": updated}
    except Exception as e:
        db.rollback()
        logger.error(f"Commit activity pipeline save failed: {e}")
        return {"updated": 0, "error": str(e)}
    finally:
        db.close()
