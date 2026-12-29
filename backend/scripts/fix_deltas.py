"""
Delta-only backfill script for daily_metrics (daily_star_delta, daily_pr_delta).
Collected values (stars, merged_prs) are NEVER modified.

Default mode is DRY-RUN (read-only). Pass --apply to write in a single transaction.
Safety guard: --apply refuses to write unless current_database() == 'repodar_scratch'
and host is local (127.0.0.1 / localhost / unix socket), unless --i-know-this-is-prod is set.

Usage:
    venv/bin/python scripts/fix_deltas.py            # dry-run (default)
    venv/bin/python scripts/fix_deltas.py --apply    # apply to repodar_scratch
"""
import argparse
import os
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from psycopg2.extras import execute_values
from sqlalchemy import text

from app.database import SessionLocal
from app.models import DailyMetric, Repository
from app.services.ingestion import compute_safe_metric_delta


def _check_scratch_guard(db, allow_prod: bool) -> None:
    dbname = db.execute(text("SELECT current_database()")).scalar()
    parsed = urlparse(os.getenv("DATABASE_URL", ""))
    host = (parsed.hostname or "").lower()
    is_local = host in ("", "localhost", "127.0.0.1", "::1")
    if not allow_prod and (dbname != "repodar_scratch" or not is_local):
        print(
            f"ABORT: --apply refused for database={dbname!r}, host={host!r}. "
            "Must be repodar_scratch on a local host (or pass --i-know-this-is-prod)."
        )
        sys.exit(2)


def main() -> None:
    parser = argparse.ArgumentParser(description="Delta-only daily_metrics backfill")
    parser.add_argument("--apply", action="store_true", help="Apply updates in one transaction")
    parser.add_argument(
        "--i-know-this-is-prod",
        action="store_true",
        help="Explicitly override the repodar_scratch/local guard",
    )
    args = parser.parse_args()

    db = SessionLocal()
    try:
        if args.apply:
            _check_scratch_guard(db, args.i_know_this_is_prod)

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

        by_repo = defaultdict(list)
        for row in rows:
            by_repo[row.repo_id].append(row)

        pr_updates = []
        star_updates = []
        repos_affected = set()
        samples = []

        for repo_id, history in by_repo.items():
            last_good_pr = 0
            last_good_stars = 0
            last_good_pr_date = None
            last_good_stars_date = None
            for row in history:
                _, new_pr_delta = compute_safe_metric_delta(row.merged_prs, last_good_pr)
                _, new_star_delta = compute_safe_metric_delta(row.stars, last_good_stars)

                if new_pr_delta != (row.daily_pr_delta or 0):
                    pr_updates.append((row.id, int(new_pr_delta)))
                    repos_affected.add(repo_id)
                    if len(samples) < 20:
                        samples.append(
                            f"  PR   {repo_names.get(repo_id, repo_id):35s} @ {row.captured_at.date()} "
                            f"(kept merged_prs={row.merged_prs}): {row.daily_pr_delta} -> {new_pr_delta} "
                            f"| baseline={last_good_pr} ({last_good_pr_date})"
                        )

                if new_star_delta != (row.daily_star_delta or 0):
                    star_updates.append((row.id, int(new_star_delta)))
                    repos_affected.add(repo_id)
                    if len(samples) < 20:
                        samples.append(
                            f"  STAR {repo_names.get(repo_id, repo_id):35s} @ {row.captured_at.date()} "
                            f"(kept stars={row.stars}): {row.daily_star_delta} -> {new_star_delta} "
                            f"| baseline={last_good_stars} ({last_good_stars_date})"
                        )

                if (row.merged_prs or 0) > 0:
                    last_good_pr = int(row.merged_prs)
                    last_good_pr_date = str(row.captured_at.date())
                if (row.stars or 0) > 0:
                    last_good_stars = int(row.stars)
                    last_good_stars_date = str(row.captured_at.date())

        mode = "APPLY" if args.apply else "DRY-RUN"
        print(f"MODE: {mode}")
        print(f"Rows scanned: {len(rows)} | Repos affected: {len(repos_affected)}")
        print(f"PR delta updates: {len(pr_updates)} | Star delta updates: {len(star_updates)}")
        for line in samples:
            print(line)

        if not args.apply:
            return

        if not pr_updates and not star_updates:
            print("Nothing to update.")
            return

        raw_conn = db.connection().connection.driver_connection
        with raw_conn.cursor() as cur:
            if pr_updates:
                execute_values(
                    cur,
                    "UPDATE daily_metrics AS d SET daily_pr_delta = v.val::integer "
                    "FROM (VALUES %s) AS v(id, val) WHERE d.id = v.id",
                    pr_updates,
                    page_size=1000,
                )
            if star_updates:
                execute_values(
                    cur,
                    "UPDATE daily_metrics AS d SET daily_star_delta = v.val::integer "
                    "FROM (VALUES %s) AS v(id, val) WHERE d.id = v.id",
                    star_updates,
                    page_size=1000,
                )
        db.commit()
        print(f"COMMITTED: updated {len(pr_updates)} PR and {len(star_updates)} star delta rows.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
