import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.middleware import APIKeyMiddleware
from app.utils.rate_limit import get_client_ip

from app.database import engine, ensure_db_schema_upgraded
from app.models import Repository, DailyMetric, ComputedMetric  # noqa — registers models
from app.models import WatchlistItem, ApiKey, RepoContributor, ForkSnapshot, EcosystemReport  # noqa
from app.models.a2a_service import A2AService, A2ACapability  # noqa — ensure A2A tables are created
from app.models.social_mention import SocialMention  # noqa
from app.models.repo_release import RepoRelease  # noqa
from app.models.subscriber import Subscriber  # noqa
from app.models.weekly_snapshot import WeeklySnapshot  # noqa
from app.models.alert_notification import AlertNotification  # noqa
from app.models.user_onboarding import UserOnboarding  # noqa
from app.models.research import (  # noqa — ensures research tables are created
    ResearchSession, ResearchMessage, ResearchPin, ResearchReport, ResearchShare
)
from app.database import Base
from app.routers import (
    repos_router,
    metrics_router,
    dashboard_router,
    reports_router,
    admin_router,
    widgets_router,
    orgs_router,
    watchlist_router,
    topics_router,
    contributors_router,
    forks_router,
    apikeys_router,
    services_router,
    feed_router,
    subscribe_router,
    search_router,
    snapshots_router,
    onboarding_router,
    profile_router,
    research_router,
    filters_router,
    forecast_router,
    export_router,
    recommendations_router,
    webhooks_router,
    collections_router,
    ecosystem_router,
)
from app.seed.seeder import seed_repos

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


# ─── RSS memory instrumentation ──────────────────────────────────────────────
import resource as _resource
import time as _time

def _rss_mib() -> float:
    """Return lifetime peak RSS (ru_maxrss) in MiB. Portable: Linux returns KB, macOS bytes."""
    try:
        raw = _resource.getrusage(_resource.RUSAGE_SELF).ru_maxrss
        import platform
        return raw / 1024 if platform.system() == "Linux" else raw / (1024 * 1024)
    except Exception:
        return 0.0

def _current_rss_mib() -> float:
    """Return current process RSS in MiB via /proc/self/statm on Linux, falling back to ru_maxrss."""
    try:
        with open("/proc/self/statm", "r", encoding="utf-8") as f:
            parts = f.read().split()
            if len(parts) >= 2:
                rss_pages = int(parts[1])
                page_size = os.sysconf("SC_PAGE_SIZE")
                return (rss_pages * page_size) / (1024 * 1024)
    except Exception:
        pass
    return _rss_mib()

def _log_rss(label: str) -> float:
    """Log current and peak process RSS and return current MiB for comparison."""
    rss_current = _current_rss_mib()
    rss_peak = _rss_mib()
    logger.info(
        f"[RSS] {label}: rss_current_mib={rss_current:.1f} rss_peak_mib={rss_peak:.1f} "
        f"ru_maxrss_mib={rss_peak:.1f} (PID={os.getpid()})"
    )
    return rss_current


# ─── In-process pipeline performance stats ───────────────────────────────────
# Stores the last pipeline run's timing and memory deltas. Exposed via
# GET /admin/system-metrics so every run can be compared against the previous.
_PIPELINE_STATS: dict = {
    "last_run_at": None,
    "rss_before_mib": None,
    "rss_after_ingestion_mib": None,
    "rss_after_scoring_mib": None,
    "rss_after_pipeline_mib": None,
    "ingestion_elapsed_s": None,
    "scoring_elapsed_s": None,
    "total_elapsed_s": None,
}


# ─── Background pipeline (APScheduler — no Redis required) ───────────────────

from app.utils.lock import pipeline_lock

async def _run_pipeline_sync(force_discovery: bool = False, include_explanations: bool = True) -> dict:
    """
    Full canonical pipeline: deduplicate → ingest → score → explain → summarize →
    releases → social mentions → commit activity → alert notifications → snapshots →
    digests → materialized view refresh → cache invalidation.
    Called by GitHub Actions (via /admin/run-all), /admin/run-all-sync, and run_pipeline.py CLI.
    Guarded by pipeline_lock to prevent concurrent overlapping executions.
    """
    from app.services.ingestion import run_daily_ingestion
    from app.services.scoring import run_daily_scoring
    from app.services.explanation import enrich_top_repos_with_explanations, enrich_repos_with_summaries
    from app.services.notification_service import dispatch_pending_watchlist_alert_emails, dispatch_digest_emails
    from app.services.releases import run_releases_pipeline
    from app.services.social_mentions import run_social_mentions_pipeline
    from app.services.commit_activity import run_commit_activity_pipeline
    from app.services.weekly_snapshots import publish_weekly_snapshot
    from app.utils.executor import run_in_pipeline_thread

    if pipeline_lock.locked():
        logger.warning("[pipeline] Pipeline execution requested but another instance is already running. Skipping execution.")
        return {"status": "skipped", "detail": "Pipeline execution already in progress."}

    async with pipeline_lock:
        from app.utils.pipeline_state import pipeline_tracker
        run_at = datetime.now(timezone.utc).isoformat()
        _PIPELINE_STATS["last_run_at"] = run_at
        pipeline_wall_t0 = _time.monotonic()

        rss_start = _log_rss("pipeline_start")
        _PIPELINE_STATS["rss_before_mib"] = rss_start

        logger.info(f"[pipeline] Starting canonical scheduled pipeline at {run_at}")

        # Phase 0: Deduplication
        try:
            from app.routers.admin import deduplicate_repositories_logic
            from app.database import SessionLocal
            def _run_heal():
                db_heal = SessionLocal()
                try:
                    deduplicate_repositories_logic(db_heal)
                except Exception as e:
                    logger.warning(f"[pipeline] Auto-deduplication failed (non-fatal): {e}")
                finally:
                    db_heal.close()

            pipeline_tracker.start("deduplication")
            await run_in_pipeline_thread(_run_heal)
        except Exception as e:
            logger.warning(f"[pipeline] Deduplication stage failed (non-fatal): {e}")

        # Phase 1: Ingestion
        try:
            pipeline_tracker.update_stage("ingestion")
            ingest_t0 = _time.monotonic()
            ingest_result = await run_daily_ingestion(force_discovery=force_discovery)
            ingest_elapsed = _time.monotonic() - ingest_t0
            _PIPELINE_STATS["ingestion_elapsed_s"] = round(ingest_elapsed, 2)
            rss_post_ingest = _log_rss("post_ingestion")
            _PIPELINE_STATS["rss_after_ingestion_mib"] = rss_post_ingest
            logger.info(
                f"[pipeline] Ingestion: inserted={ingest_result.get('inserted',0)} "
                f"updated={ingest_result.get('updated',0)} failed={ingest_result.get('failed',0)} "
                f"elapsed={ingest_elapsed:.1f}s rss_delta={rss_post_ingest - rss_start:+.1f} MiB"
            )
        except Exception as e:
            logger.error(f"[pipeline] Ingestion failed: {e}", exc_info=True)
            pipeline_tracker.end(success=False)
            return {"run_at": run_at, "status": "error", "phase": "ingestion", "detail": str(e)}

        # Phase 2: Scoring
        try:
            pipeline_tracker.update_stage("scoring")
            scoring_t0 = _time.monotonic()
            score_result = await run_in_pipeline_thread(run_daily_scoring)
            scoring_elapsed = _time.monotonic() - scoring_t0
            _PIPELINE_STATS["scoring_elapsed_s"] = round(scoring_elapsed, 2)
            rss_post_scoring = _log_rss("post_scoring")
            _PIPELINE_STATS["rss_after_scoring_mib"] = rss_post_scoring
            logger.info(
                f"[pipeline] Scoring: scored={score_result.get('scored',0)} "
                f"failed={score_result.get('failed',0)} "
                f"elapsed={scoring_elapsed:.1f}s rss_delta={rss_post_scoring - rss_start:+.1f} MiB"
            )
        except Exception as e:
            logger.error(f"[pipeline] Scoring failed: {e}", exc_info=True)
            score_result = {"scored": 0, "failed": 0, "alerts": 0, "categories_cached": 0, "date": None}

        # Phase 3: Explanations & Summaries (LLM enrichment)
        explain_count = 0
        summary_count = 0
        if include_explanations:
            try:
                pipeline_tracker.update_stage("explanations")
                explain_count = await run_in_pipeline_thread(enrich_top_repos_with_explanations, 20)
                logger.info(f"[pipeline] Explanations: {explain_count}")
            except Exception as e:
                logger.warning(f"[pipeline] Explanation generation failed (non-fatal): {e}")
            try:
                pipeline_tracker.update_stage("summaries")
                summary_count = await run_in_pipeline_thread(enrich_repos_with_summaries, 30)
                logger.info(f"[pipeline] Summaries: {summary_count}")
            except Exception as e:
                logger.warning(f"[pipeline] Summary generation failed (non-fatal): {e}")

        # Phase 4: Releases
        releases_result = {"written": 0}
        try:
            pipeline_tracker.update_stage("releases")
            releases_result = await run_releases_pipeline(top_n=100)
            logger.info(f"[pipeline] Releases: {releases_result}")
        except Exception as e:
            logger.warning(f"[pipeline] Releases pipeline failed (non-fatal): {e}")

        # Phase 5: Social Mentions
        social_result = {"written": 0}
        try:
            pipeline_tracker.update_stage("social_mentions")
            social_result = await run_social_mentions_pipeline(top_n=50)
            logger.info(f"[pipeline] Social mentions: {social_result}")
        except Exception as e:
            logger.warning(f"[pipeline] Social mentions failed (non-fatal): {e}")

        # Phase 6: Commit Activity
        commit_result = {"updated": 0}
        try:
            pipeline_tracker.update_stage("commit_activity")
            commit_result = await run_commit_activity_pipeline(top_n=100)
            logger.info(f"[pipeline] Commit activity: {commit_result}")
        except Exception as e:
            logger.warning(f"[pipeline] Commit activity failed (non-fatal): {e}")

        # Phase 7: Watchlist Alert Notifications
        notification_result = {"sent": 0, "failed": 0, "skipped": 0}
        try:
            pipeline_tracker.update_stage("notifications")
            notification_result = await dispatch_pending_watchlist_alert_emails()
            logger.info(f"[pipeline] Alert notifications: {notification_result}")
        except Exception as e:
            logger.warning(f"[pipeline] Alert notifications failed (non-fatal): {e}")

        # Phase 8: Weekly Snapshot
        snapshot_result = {"status": "skipped"}
        try:
            pipeline_tracker.update_stage("snapshots")
            snapshot_result = await run_in_pipeline_thread(publish_weekly_snapshot)
            logger.info(f"[pipeline] Weekly snapshot: {snapshot_result}")
        except Exception as e:
            logger.warning(f"[pipeline] Weekly snapshot failed (non-fatal): {e}")

        # Phase 9: Digest Emails
        daily_digest_result = {"sent": 0, "skipped": 0}
        weekly_digest_result = {"sent": 0, "skipped": 0}
        monthly_digest_result = {"sent": 0, "skipped": 0}
        try:
            pipeline_tracker.update_stage("digests")
            now_utc = datetime.now(timezone.utc)
            if now_utc.hour >= 9:
                daily_digest_result = await dispatch_digest_emails("daily")
                if now_utc.weekday() == 0:  # Monday
                    weekly_digest_result = await dispatch_digest_emails("weekly")
                if now_utc.day == 1:  # 1st of month
                    monthly_digest_result = await dispatch_digest_emails("monthly")
                logger.info(
                    f"[pipeline] Digests: daily={daily_digest_result.get('sent',0)} "
                    f"weekly={weekly_digest_result.get('sent',0)} monthly={monthly_digest_result.get('sent',0)}"
                )
        except Exception as e:
            logger.warning(f"[pipeline] Digest dispatch failed (non-fatal): {e}")

        # Phase 10: Refresh materialized views concurrently on PostgreSQL
        def _refresh_views():
            from app.database import SessionLocal
            from sqlalchemy import text
            db_session = SessionLocal()
            try:
                if db_session.bind.dialect.name == "postgresql":
                    logger.info("[pipeline] Refreshing materialized views concurrently...")
                    db_session.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_language_radar"))
                    db_session.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_topic_momentum"))
                    db_session.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_leaderboard"))
                    db_session.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_org_health"))
                    db_session.commit()
                    logger.info("[pipeline] Materialized views refreshed successfully.")
            finally:
                db_session.close()

        try:
            pipeline_tracker.update_stage("materialized_view_refresh")
            await run_in_pipeline_thread(_refresh_views)
        except Exception as e:
            logger.warning(f"[pipeline] Failed to refresh materialized views: {e}")

        # Phase 11: Invalidate specific cache namespaces to avoid database load spikes
        try:
            pipeline_tracker.update_stage("cache_invalidation")
            from fastapi_cache import FastAPICache
            backend = FastAPICache.get_backend()
            if backend:
                namespaces_to_clear = ["repo", "dashboard", "forecast", "recommendation", "fork", "feed"]
                for ns in namespaces_to_clear:
                    await backend.clear(namespace=ns)
                logger.info(f"[pipeline] Targeted cache namespaces invalidated successfully post-sync: {namespaces_to_clear}")
        except Exception as e:
            logger.warning(f"[pipeline] Targeted cache invalidation failed: {e}")

        # Phase 12: Purge Cloudflare Edge Cache if configured
        try:
            from app.utils.cloudflare import purge_cloudflare_cache
            await purge_cloudflare_cache()
        except Exception as e:
            logger.warning(f"[pipeline] Cloudflare Edge Cache purge failed: {e}")

        pipeline_tracker.end(success=True)
        total_elapsed = _time.monotonic() - pipeline_wall_t0
        _PIPELINE_STATS["total_elapsed_s"] = round(total_elapsed, 2)
        rss_end = _log_rss("pipeline_end")
        _PIPELINE_STATS["rss_after_pipeline_mib"] = rss_end
        logger.info(
            f"[pipeline] COMPLETE: total_elapsed={total_elapsed:.1f}s "
            f"rss_start={rss_start:.1f} MiB rss_end={rss_end:.1f} MiB "
            f"net_rss_delta={rss_end - rss_start:+.1f} MiB"
        )

        return {
            "run_at": run_at,
            "status": "complete",
            "discovered": ingest_result.get("discovered", 0),
            "reactivated": ingest_result.get("reactivated", 0),
            "inserted": ingest_result.get("inserted", 0),
            "updated": ingest_result.get("updated", 0),
            "ingested": ingest_result.get("ingested", 0),
            "failed_ingestion": ingest_result.get("failed", 0),
            "scored": score_result.get("scored", 0),
            "failed_scoring": score_result.get("failed", 0),
            "alerts_generated": score_result.get("alerts", 0),
            "categories_cached": score_result.get("categories_cached", 0),
            "explanations": explain_count,
            "summaries": summary_count,
            "releases_written": releases_result.get("written", 0),
            "social_mentions_written": social_result.get("written", 0),
            "commit_activity_updated": commit_result.get("updated", 0),
            "alert_emails_sent": notification_result.get("sent", 0),
            "weekly_snapshot": snapshot_result.get("status", "none"),
            "daily_digest_sent": daily_digest_result.get("sent", 0),
            "scoring_date": str(score_result.get("date")) if score_result.get("date") else None,
        }


def _schedule_pipeline():
    """
    Set up APScheduler to run the full pipeline every 2 hours.
    APScheduler runs in-process — no Redis or separate worker needed.
    """
    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from apscheduler.triggers.cron import CronTrigger

        scheduler = AsyncIOScheduler(timezone="UTC")

        async def _job():
            result = await _run_pipeline_sync(include_explanations=True)
            logger.info(f"[scheduler] Pipeline job finished: {result}")

        # Every 2 hours: 00:00, 02:00, 04:00, ..., 22:00 UTC
        scheduler.add_job(_job, CronTrigger(hour="*/2", minute=0), id="pipeline_2h", replace_existing=True)

        async def _a2a_job():
            from app.services.a2a_ingestion import run_a2a_discovery_pipeline
            logger.info("[a2a_scheduler] Starting A2A discovery pipeline")
            try:
                await run_a2a_discovery_pipeline()
                logger.info("[a2a_scheduler] A2A discovery pipeline complete")
            except Exception as exc:
                logger.error(f"[a2a_scheduler] A2A pipeline failed: {exc}", exc_info=True)

        # Daily A2A discovery at 02:00 UTC
        scheduler.add_job(_a2a_job, CronTrigger(hour=2, minute=0), id="a2a_discovery_24h", replace_existing=True)

        scheduler.start()
        logger.info("APScheduler started")
        return scheduler
    except Exception as e:
        logger.warning(f"APScheduler init failed: {e}")
        return None


# ─── Startup / Shutdown ──────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Register a rotating file log handler (max 10 MB × 3 backups)
    try:
        file_handler = RotatingFileHandler("./pipeline.log", maxBytes=10_000_000, backupCount=3)
        file_handler.setFormatter(logging.Formatter('%(asctime)s | %(levelname)s | %(name)s | %(message)s'))
        logging.getLogger().addHandler(file_handler)
        logging.getLogger("app.admin").addHandler(file_handler)
        logging.getLogger("app.services.ingestion").addHandler(file_handler)
        logging.getLogger("app.services.scoring").addHandler(file_handler)
        logger.info("Rotating file logging handler registered to ./pipeline.log.")
    except Exception as e:
        logger.warning(f"Failed to register file logging handler: {e}")

    logger.info("Repodar starting up...")
    _log_rss("startup")  # Phase 0: baseline RSS measurement at cold start

    # Validate Clerk JWKS configuration (fail loudly in logs if missing)
    from app.auth import validate_auth_configuration
    validate_auth_configuration()

    # Validate Resend email configuration at startup
    from app.services.email_service import validate_email_config
    validate_email_config()

    # Validate LLM configurations
    try:
        from app.utils.llm_providers import validate_llm_configuration
        await validate_llm_configuration()
    except Exception as e:
        logger.error(f"Failed to validate LLM configurations during startup: {e}")

    # Create all tables (idempotent)
    Base.metadata.create_all(bind=engine)
    ensure_db_schema_upgraded(engine)
    logger.info("Database tables ensured.")

    # Seed repos from YAML (idempotent, gated behind RUN_SEED_ON_STARTUP)
    if os.getenv("RUN_SEED_ON_STARTUP", "false").lower() == "true":
        try:
            inserted = seed_repos()
            logger.info(f"Seed: {inserted} new repos inserted.")
        except Exception as e:
            logger.error(f"Seed failed (non-fatal): {e}")
    else:
        logger.info("Startup seeding skipped (RUN_SEED_ON_STARTUP=false).")

    # Start in-process 2-hour scheduler (configurable via env var, defaults to false)
    if os.getenv("ENABLE_IN_APP_SCHEDULER", "false").lower() == "true":
        scheduler = _schedule_pipeline()
        logger.info("In-app APScheduler started.")
    else:
        scheduler = None
        logger.info("In-app APScheduler is disabled (ENABLE_IN_APP_SCHEDULER=false).")

    # Initialize Redis caching with fallback to in-memory caching if Redis is offline
    try:
        from redis import asyncio as aioredis
        from fastapi_cache import FastAPICache
        from fastapi_cache.backends.redis import RedisBackend

        redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
        redis = aioredis.from_url(redis_url, encoding="utf8", decode_responses=False)
        
        # Test connection quickly (1.5s timeout) to ensure Redis is actually up
        await asyncio.wait_for(redis.ping(), timeout=1.5)

        # ── Enforce Redis memory cap to prevent unbounded cache growth ──────
        # Measured baseline: 7.8 MB. Cap at 50 MB (6× headroom). LRU eviction
        # preserves the hottest cache keys (dashboard, leaderboard) automatically.
        try:
            await redis.config_set("maxmemory", "52428800")  # 50 MiB
            await redis.config_set("maxmemory-policy", "allkeys-lru")
            logger.info("[Redis] Memory cap set: 50 MiB, allkeys-lru eviction.")
        except Exception as redis_cfg_err:
            logger.warning(f"[Redis] Memory cap config failed (non-fatal): {redis_cfg_err}")

        FastAPICache.init(RedisBackend(redis), prefix="fastapi-cache")
        logger.info("FastAPI-Cache initialized with Redis.")
    except Exception as e:
        logger.warning(f"Failed to initialize Redis cache: {e}. Falling back to BoundedInMemoryBackend.")
        try:
            from collections import OrderedDict
            from fastapi_cache import FastAPICache
            from fastapi_cache.backends.inmemory import InMemoryBackend, Value

            class BoundedInMemoryBackend(InMemoryBackend):
                def __init__(self, max_entries: int = 256):
                    self._max_entries = max_entries
                    self._store = OrderedDict()

                def _get(self, key: str):
                    v = self._store.get(key)
                    if v:
                        if v.ttl_ts < self._now:
                            del self._store[key]
                        else:
                            self._store.move_to_end(key)
                            return v
                    return None

                async def set(self, key: str, value: bytes, expire=None) -> None:
                    async with self._lock:
                        self._store[key] = Value(value, self._now + (expire or 0))
                        self._store.move_to_end(key)
                        while len(self._store) > self._max_entries:
                            self._store.popitem(last=False)

            FastAPICache.init(BoundedInMemoryBackend(max_entries=256), prefix="fastapi-cache")
            logger.info("FastAPI-Cache initialized with BoundedInMemoryBackend fallback (max_entries=256).")
        except Exception as fallback_err:
            logger.error(f"Failed to initialize BoundedInMemoryBackend: {fallback_err}")

    logger.info("Repodar ready.")
    yield

    # Graceful shutdown
    if scheduler:
        scheduler.shutdown(wait=False)
        logger.info("APScheduler stopped.")
    
    from app.utils.executor import pipeline_executor
    pipeline_executor.shutdown(wait=False)
    logger.info("Pipeline ThreadPoolExecutor stopped.")
    logger.info("Repodar shutting down.")


# ─── App ─────────────────────────────────────────────────────────────────────

_is_dev = os.getenv("APP_ENV", "development") == "development"

app = FastAPI(
    title="Repodar",
    description="Real-time GitHub AI/ML ecosystem radar — trending repos, star velocity, sustainability scores.",
    version="1.0.0",
    lifespan=lifespan,
    # Disable interactive docs in production to prevent endpoint enumeration
    docs_url="/docs" if _is_dev else None,
    redoc_url="/redoc" if _is_dev else None,
)

# ── Rate limiter (slowapi) ────────────────────────────────────────────────────
# Uses client IP as key. The limiter instance is imported by routers that
# need per-endpoint rate limiting (e.g. the STT endpoint).
limiter = Limiter(key_func=get_client_ip, default_limits=[])
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


# CORS — allow frontend dev server and production domains
origins_env = os.getenv("ALLOWED_ORIGINS")
if origins_env:
    allowed_origins = [o.strip() for o in origins_env.split(",") if o.strip()]
else:
    allowed_origins = [
        # Local development
        "http://localhost:3000",
        "http://localhost:3099",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:3099",
        "http://127.0.0.1:5173",
        # Vercel production + preview deployments
        "https://repodar.vercel.app",
        "https://repodar-git-main-saikumargudellys-projects.vercel.app",
        # Railway
        "https://repodar.up.railway.app",
        # Custom domains
        "https://repodar.io",
        "https://www.repodar.io",
        "https://repodar-fastapi.duckdns.org",
    ]

# Also allow Vercel preview URLs (*.vercel.app) via regex matching
allowed_origin_regex = os.getenv(
    "ALLOWED_ORIGIN_REGEX",
    r"https://repodar.*\.vercel\.app",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=allowed_origin_regex,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    # Explicit allowlist — never use ["*"] with allow_credentials=True
    allow_headers=[
        "Content-Type",
        "Authorization",
        "X-API-Key",
        "X-Admin-Key",
        "X-Clerk-User-Id",
        "X-User-Id",
    ],
)

from app.middleware import LoggingMiddleware
app.add_middleware(LoggingMiddleware)

# API Key middleware — validates X-API-Key for /api/v1/* routes
app.add_middleware(APIKeyMiddleware)

# Edge Cache Control middleware — sets Cache-Control header for Cloudflare/browsers
from app.middleware import CacheControlMiddleware
app.add_middleware(CacheControlMiddleware)

# ─── Routers ─────────────────────────────────────────────────────────────────

# metrics_router must come before repos_router — repos_router has a /{repo_id:path}
# catch-all that would swallow /uuid/metrics, /uuid/scores etc. if registered first.
app.include_router(metrics_router)
app.include_router(repos_router)
app.include_router(dashboard_router)
app.include_router(reports_router)
app.include_router(admin_router)
app.include_router(widgets_router)
app.include_router(orgs_router)
app.include_router(watchlist_router)
app.include_router(topics_router)
app.include_router(contributors_router)
app.include_router(forks_router)
app.include_router(apikeys_router)
app.include_router(services_router)
app.include_router(feed_router)
app.include_router(subscribe_router)
app.include_router(search_router)
app.include_router(snapshots_router)
app.include_router(onboarding_router)
app.include_router(profile_router)
app.include_router(research_router)
app.include_router(filters_router)
app.include_router(forecast_router)
app.include_router(export_router)
app.include_router(recommendations_router)
app.include_router(webhooks_router)
app.include_router(collections_router)
app.include_router(ecosystem_router)

# ─── Public API v1 (X-API-Key required) ──────────────────────────────────────
from app.routers.public_api import router as public_api_router
app.include_router(public_api_router)


# ─── Health ──────────────────────────────────────────────────────────────────

from fastapi import Depends
from sqlalchemy.orm import Session
from app.database import get_db

@app.get("/health", tags=["Health"])
def health(db: Session = Depends(get_db)):
    from sqlalchemy import text
    status = {"status": "ok", "service": "Repodar v1.0", "db": "ok", "redis": "ok"}
    try:
        db.execute(text("SELECT 1"))
    except Exception as e:
        status["db"] = f"error: {str(e)}"
        status["status"] = "error"
        
    try:
        from fastapi_cache import FastAPICache
        backend = FastAPICache.get_backend()
        if not backend:
            status["redis"] = "Not initialized"
        else:
            status["redis"] = backend.__class__.__name__
    except Exception as e:
        status["redis"] = f"error: {str(e)}"
        
    from fastapi.responses import JSONResponse
    if status["status"] == "error":
        return JSONResponse(content=status, status_code=503)
        
    return status


@app.get("/", tags=["Health"])
def root():
    return {
        "service": "Repodar",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/health",
    }
