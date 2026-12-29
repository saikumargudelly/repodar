import argparse
import asyncio
import fcntl
import logging
import os
import sys

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("run_pipeline")

# Ensure backend/ is on sys.path regardless of caller CWD
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

LOCK_PATH = "/tmp/repodar_pipeline.lock"


async def _init_cache_if_available() -> None:
    """Best-effort Redis cache init so Phase 11 cache invalidation succeeds."""
    try:
        from redis import asyncio as aioredis
        from fastapi_cache import FastAPICache
        from fastapi_cache.backends.redis import RedisBackend

        redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
        redis = aioredis.from_url(redis_url, encoding="utf8", decode_responses=False)
        await asyncio.wait_for(redis.ping(), timeout=1.5)
        FastAPICache.init(RedisBackend(redis), prefix="fastapi-cache")
    except Exception as exc:
        logger.debug(f"Redis cache init skipped in CLI runner: {exc}")


async def _run(force_discovery: bool) -> int:
    from app.main import _run_pipeline_sync

    await _init_cache_if_available()
    result = await _run_pipeline_sync(
        force_discovery=force_discovery,
        include_explanations=True,
    )
    status = result.get("status") if isinstance(result, dict) else None
    if status == "error":
        logger.error(f"Pipeline finished with error: {result}")
        return 1
    logger.info(f"Pipeline completed: {result}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the Repodar canonical ingestion/scoring/enrichment pipeline once and exit."
    )
    parser.add_argument(
        "--force-discovery",
        action="store_true",
        help="Force full GitHub discovery search regardless of discovery interval.",
    )
    args = parser.parse_args()

    lock_fd = open(LOCK_PATH, "a+")
    try:
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        logger.warning("Another pipeline process holds %s; exiting.", LOCK_PATH)
        lock_fd.close()
        return 1

    lock_fd.seek(0)
    lock_fd.truncate()
    lock_fd.write(str(os.getpid()))
    lock_fd.flush()
    try:
        return asyncio.run(_run(force_discovery=args.force_discovery))
    except Exception:
        logger.exception("Pipeline failed with unhandled exception")
        return 1
    finally:
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        lock_fd.close()


if __name__ == "__main__":
    sys.exit(main())
