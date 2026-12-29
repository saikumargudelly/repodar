"""
Read-only dry-run script to preview DELTA-ONLY corrections in daily_metrics.
Collected values (stars, merged_prs) are kept untouched; only daily_star_delta
and daily_pr_delta are recomputed against the last prior positive baseline.

This script NEVER writes to the database. Run from backend/:
    .venv/bin/python scripts/dry_run_fix_deltas.py
"""
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal
from app.models import DailyMetric, Repository
from app.services.ingestion import compute_safe_metric_delta


def main() -> None:
    db = SessionLocal()
    try:
        repo_names = {
            r.id: f"{r.owner}/{r.name}"
            for r in db.query(Repository.id, Repository.owner, Repository.name).all()
        }
        rows = (
            db.query(
                DailyMetric.id,
                DailyMetric.repo_id,
                DailyMetric.captured_at,
                DailyMetric.stars,
                DailyMetric.daily_star_delta,
                DailyMetric.merged_prs,
                DailyMetric.daily_pr_delta,
            )
            .order_by(DailyMetric.repo_id.asc(), DailyMetric.captured_at.asc())
            .all()
        )
    finally:
        db.close()

    by_repo = defaultdict(list)
    for row in rows:
        by_repo[row.repo_id].append(row)

    pr_delta_fixes = 0
    star_delta_fixes = 0
    repos_affected = set()
    changes = []

    for repo_id, history in by_repo.items():
        last_good_pr = 0
        last_good_pr_date = None
        last_good_stars = 0
        last_good_stars_date = None
        for row in history:
            _, new_pr_delta = compute_safe_metric_delta(row.merged_prs, last_good_pr)
            _, new_star_delta = compute_safe_metric_delta(row.stars, last_good_stars)

            if new_pr_delta != (row.daily_pr_delta or 0):
                pr_delta_fixes += 1
                repos_affected.add(repo_id)
                diff = abs((row.daily_pr_delta or 0) - new_pr_delta)
                src = f"last_good_pr={last_good_pr} ({last_good_pr_date})" if last_good_pr > 0 else "no prior positive (first good row)"
                changes.append((
                    diff,
                    f"  PR   {repo_names.get(repo_id, repo_id):35s} @ {row.captured_at.date()} "
                    f"(kept merged_prs={row.merged_prs}): delta {row.daily_pr_delta} -> {new_pr_delta} | baseline: {src}"
                ))

            if new_star_delta != (row.daily_star_delta or 0):
                star_delta_fixes += 1
                repos_affected.add(repo_id)
                diff = abs((row.daily_star_delta or 0) - new_star_delta)
                src = f"last_good_stars={last_good_stars} ({last_good_stars_date})" if last_good_stars > 0 else "no prior positive (first good row)"
                changes.append((
                    diff,
                    f"  STAR {repo_names.get(repo_id, repo_id):35s} @ {row.captured_at.date()} "
                    f"(kept stars={row.stars}): delta {row.daily_star_delta} -> {new_star_delta} | baseline: {src}"
                ))

            if (row.merged_prs or 0) > 0:
                last_good_pr = int(row.merged_prs)
                last_good_pr_date = str(row.captured_at.date())
            if (row.stars or 0) > 0:
                last_good_stars = int(row.stars)
                last_good_stars_date = str(row.captured_at.date())

    changes.sort(key=lambda x: x[0], reverse=True)
    print("DRY RUN ONLY — DELTA-ONLY (collected stars/merged_prs kept untouched, no DB writes)")
    print(f"Total daily_metrics rows scanned: {len(rows)}")
    print(f"Repos affected: {len(repos_affected)}")
    print(f"PR delta rows needing correction: {pr_delta_fixes}")
    print(f"Star delta rows needing correction: {star_delta_fixes}")
    print("Top 20 largest delta corrections:")
    for _, line in changes[:20]:
        print(line)


if __name__ == "__main__":
    main()
