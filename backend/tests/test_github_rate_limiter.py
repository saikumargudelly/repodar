"""
Slice 2 tests for the head-only priority `AsyncRateLimiter`, lane-semaphore ordering,
secondary 403 backoff, interactive `/search` + `/dashboard/leaderboard` deadlines,
conditional leaderboard caching (preserving namespace & key format), and
`FULL_SEARCH_INTERVAL = 3h45m` around a 4-hour cron boundary.
"""

import asyncio
import time
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services import github_search


class _FakeResp:
    def __init__(self, status: int, headers: dict | None = None, payload: dict | None = None):
        self.status = status
        self.headers = headers or {}
        self._payload = payload or {}

    async def json(self):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


def test_limiter_monotonic_spacing_no_initial_burst():
    """Verify burst=1 monotonic slot spacing (no cold burst of multiple requests at t=0)."""
    async def _run():
        limiter = github_search.AsyncRateLimiter(rate_limit=60, period=1.2)  # min_interval = 0.02s
        # First 4 calls must be spaced ~0.02s apart — NOT granted together at t=0
        timestamps = []
        for _ in range(4):
            assert await limiter.acquire() is True
            timestamps.append(time.monotonic())
        deltas = [timestamps[i] - timestamps[i - 1] for i in range(1, len(timestamps))]
        assert all(d >= 0.015 for d in deltas), f"Expected monotonic spacing, got deltas={deltas}"

    asyncio.run(_run())


def test_non_head_waiters_do_not_busy_loop_on_ticks_or_penalize():
    """
    Spawn 5 concurrent waiters on a slow limiter. Verify non-head waiters remain parked
    on their own asyncio.Event (wake count stays O(1), zero polling/busy-looping)
    even across ticks and a mid-flight penalize().
    """
    async def _run():
        limiter = github_search.AsyncRateLimiter(rate_limit=10, period=0.4)  # min_interval = 0.04s
        # Wrap asyncio.wait_for to count how many times each waiter re-enters wait
        orig_wait_for = asyncio.wait_for
        wait_entries = {"count": 0}

        async def _counting_wait_for(aw, timeout=None):
            wait_entries["count"] += 1
            return await orig_wait_for(aw, timeout=timeout)

        order: list[int] = []
        with patch("app.services.github_search.asyncio.wait_for", side_effect=_counting_wait_for):
            async def _worker(idx: int):
                ok = await limiter.acquire()
                assert ok is True
                order.append(idx)

            tasks = [asyncio.create_task(_worker(i)) for i in range(5)]
            await asyncio.sleep(0.01)
            # Trigger a mid-flight cooldown extension while 4 waiters are queued
            limiter.penalize(0.06)
            await asyncio.gather(*tasks)

        assert len(order) == 5
        # Only the head does timed sleeps; 4 non-head waiters shouldn't spin!
        # Bounded generously below N^2 while catching any polling loop.
        assert wait_entries["count"] <= 10, f"Too many wait_for entries: {wait_entries['count']}"

    asyncio.run(_run())


def test_waiter_cancellation_and_disconnect_wakes_next_head_cleanly():
    """Cancelling the head waiter must remove it in `finally` and wake the next waiter immediately."""
    async def _run():
        limiter = github_search.AsyncRateLimiter(rate_limit=10, period=0.5)  # min_interval = 0.05s
        assert await limiter.acquire() is True  # consume slot 0

        w1 = asyncio.create_task(limiter.acquire())
        w2 = asyncio.create_task(limiter.acquire())
        await asyncio.sleep(0.005)
        w1.cancel()
        try:
            await w1
        except asyncio.CancelledError:
            pass

        # w2 must be promoted and succeed without stalling
        t0 = time.monotonic()
        ok = await asyncio.wait_for(w2, timeout=0.5)
        elapsed = time.monotonic() - t0
        assert ok is True
        assert elapsed < 0.25
        assert len(limiter._high_waiters) == 0
        assert len(limiter._low_waiters) == 0

    asyncio.run(_run())


def test_limiter_max_wait_timeout_consumes_zero_slots():
    """A caller whose max_wait expires must return False and must NOT advance next_slot_at."""
    async def _run():
        limiter = github_search.AsyncRateLimiter(rate_limit=1, period=0.2)  # min_interval = 0.2s
        assert await limiter.acquire() is True
        slot_before = limiter.next_slot_at

        ok = await limiter.acquire(max_wait=0.05)
        assert ok is False
        assert limiter.next_slot_at == slot_before

        # Interactive priority waiter with generous deadline also preempts queued pipeline waiter
        events: list[str] = []

        async def _low():
            if await limiter.acquire(priority=False):
                events.append("low")

        async def _high():
            await asyncio.sleep(0.01)
            if await limiter.acquire(priority=True):
                events.append("high")

        await asyncio.gather(_low(), _high())
        assert events == ["high", "low"]

    asyncio.run(_run())


def test_full_pipeline_semaphore_neither_blocks_interactive_deadline_nor_bunches_starts():
    """
    1. When both pipeline sockets are held by slow HTTP requests, an interactive request
       still acquires `_INTERACTIVE_SEARCH_SEMAPHORE` immediately with zero delay.
    2. Acquiring the lane semaphore BEFORE the limiter slot guarantees request starts
       never bunch together after slow sockets release.
    """
    async def _run():
        limiter = github_search.AsyncRateLimiter(rate_limit=20, period=0.8)  # min_interval = 0.04s
        pipe_sem = github_search._PIPELINE_SEARCH_SEMAPHORE.get()
        assert pipe_sem._value == 2

        # Hold both pipeline semaphore permits to simulate 2 stuck slow pipeline sockets
        await pipe_sem.acquire()
        await pipe_sem.acquire()
        try:
            t0 = time.monotonic()
            inter_sem = await github_search._acquire_lane_semaphore(
                priority=True, deadline=t0 + 0.5
            )
            assert inter_sem is not None
            assert (time.monotonic() - t0) < 0.05
            inter_sem.release()

            # Meanwhile a pipeline caller with short deadline times out cleanly
            timed_out_pipe = await github_search._acquire_lane_semaphore(
                priority=False, deadline=time.monotonic() + 0.03
            )
            assert timed_out_pipe is None
        finally:
            pipe_sem.release()
            pipe_sem.release()

        # Verify semaphore -> limiter ordering prevents bunched starts across 4 pipeline requests
        start_times: list[float] = []

        def _fake_slow_get(url, headers=None, params=None, timeout=None):
            start_times.append(time.monotonic())

            class _SlowResp:
                status = 200
                headers = {"X-RateLimit-Remaining": "25", "X-RateLimit-Reset": str(int(time.time()) + 60)}

                async def json(self):
                    await asyncio.sleep(0.06)  # slower than 0.04s min_interval
                    return {"items": [{"full_name": "a/b"}]}

                async def __aenter__(self):
                    return self

                async def __aexit__(self, *args):
                    return False

            return _SlowResp()

        sess = MagicMock()
        sess.get = MagicMock(side_effect=_fake_slow_get)
        with patch.object(github_search, "_SEARCH_LIMITER", limiter):
            await asyncio.gather(*[
                github_search._search_api(sess, f"q-{i}", priority=False)
                for i in range(4)
            ])

        assert len(start_times) == 4
        start_times.sort()
        gaps = [start_times[i] - start_times[i - 1] for i in range(1, len(start_times))]
        assert all(g >= 0.035 for g in gaps), f"Request starts bunched after slow sockets: gaps={gaps}"

    asyncio.run(_run())


def test_secondary_403_without_headers_waits_at_least_60s():
    """Secondary 403 (remaining > 0 or no Retry-After) must back off >= 60s and penalize limiter."""
    sleep_calls: list[float] = []
    penalize_calls: list[float] = []

    responses = [
        _FakeResp(403, {"X-RateLimit-Remaining": "24", "X-RateLimit-Reset": str(int(time.time()) + 2)}),
        _FakeResp(200, {"X-RateLimit-Remaining": "23", "X-RateLimit-Reset": str(int(time.time()) + 60)}, {"items": [{"full_name": "ok/repo"}]}),
    ]
    sess = MagicMock()
    sess.get = MagicMock(side_effect=lambda *a, **kw: responses.pop(0))

    async def _fake_sleep(sec):
        sleep_calls.append(sec)

    async def _run():
        with patch.object(github_search._SEARCH_LIMITER, "acquire", AsyncMock(return_value=True)), \
             patch.object(github_search._SEARCH_LIMITER, "penalize", side_effect=penalize_calls.append), \
             patch("app.services.github_search.asyncio.sleep", side_effect=_fake_sleep):
            return await github_search._search_api(sess, "topic:llm")

    items = asyncio.run(_run())
    assert items == [{"full_name": "ok/repo"}]
    assert len(sleep_calls) == 1 and sleep_calls[0] >= 60.0
    assert len(penalize_calls) == 1 and penalize_calls[0] >= 60.0


def test_search_router_end_to_end_deadline_headers_and_db_fallback():
    """
    `_do_github_search` must call `observe_headers()` and `penalize()` on 403,
    and `_search_github_api` must suppress the secondary `simple_q` retry when rate-limited.
    """
    from app.routers import search as search_router

    seen_calls = 0
    observed: list[dict] = []
    penalized: list[float] = []

    def _fake_get(url, headers=None, params=None, timeout=None):
        nonlocal seen_calls
        seen_calls += 1
        return _FakeResp(403, {"X-RateLimit-Remaining": "20", "X-RateLimit-Reset": str(int(time.time()) + 3)})

    fake_session = MagicMock()
    fake_session.get = MagicMock(side_effect=_fake_get)
    fake_session.__aenter__ = AsyncMock(return_value=fake_session)
    fake_session.__aexit__ = AsyncMock(return_value=False)

    filters = search_router.ParsedFilters(
        raw_query="fast inference",
        github_search_query="fast inference stars:>50",
        keywords=["fast", "inference"],
    )

    with patch.object(search_router, "GITHUB_TOKEN", "test-token"), \
         patch.object(github_search._SEARCH_LIMITER, "acquire", AsyncMock(return_value=True)), \
         patch.object(github_search._SEARCH_LIMITER, "observe_headers", side_effect=lambda h: observed.append(dict(h))), \
         patch.object(github_search._SEARCH_LIMITER, "penalize", side_effect=penalized.append), \
         patch("app.routers.search.aiohttp.ClientSession", return_value=fake_session):
        items = asyncio.run(search_router._search_github_api(filters))

    assert items == []
    assert seen_calls == 1, "Must suppress simple_q retry after 403 rate limit"
    assert len(observed) == 1
    assert len(penalized) == 1 and penalized[0] >= 60.0


def test_dashboard_leaderboard_3_queries_under_2_to_3s_latency_while_pipeline_busy():
    """
    Simulate dashboard's 3 coalesced GitHub queries with 2.5s HTTP latency while the
    pipeline just fired a slot (3.0s min_interval at 20 RPM) using the configured 8.0s
    deadline (under frontend REQUEST_TIMEOUT_MS = 10s). Verify the deadline cuts off
    slow calls cleanly with partial results that are NOT written to FastAPICache.
    """
    from app.routers import dashboard as dash_router
    from fastapi_cache import FastAPICache
    from fastapi_cache.backends.inmemory import InMemoryBackend

    assert dash_router._LEADERBOARD_GITHUB_DEADLINE_SECS == 8.0

    backend = InMemoryBackend()
    backend._store.clear()
    FastAPICache.init(backend, prefix=FastAPICache.get_prefix() or "fastapi-cache-test")
    active_prefix = FastAPICache.get_prefix()
    expected_key = f"{active_prefix}:dashboard:leaderboard:7d:all:devtools:10"

    scale = 0.2  # 1 simulated second -> 0.2 real seconds (600ms margin vs CI jitter)
    min_interval = 3.0 * scale
    http_latency = 2.5 * scale
    limiter = github_search.AsyncRateLimiter(rate_limit=1, period=min_interval)

    def _slow_get(url, headers=None, params=None, timeout=None):
        class _DelayedResp:
            status = 200
            headers = {"X-RateLimit-Remaining": "25", "X-RateLimit-Reset": str(int(time.time()) + 60)}

            async def json(self):
                await asyncio.sleep(http_latency)
                q = (params or {}).get("q", "")
                return {
                    "items": [{
                        "full_name": f"org/repo-{abs(hash(q)) % 10000}",
                        "stargazers_count": 500,
                        "forks_count": 20,
                        "open_issues_count": 2,
                        "description": "Slow repo",
                        "language": "Python",
                        "topics": ["devtools"],
                        "created_at": "2026-01-01T00:00:00Z",
                        "pushed_at": "2026-12-28T00:00:00Z",
                    }]
                }

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        return _DelayedResp()

    sess = MagicMock()
    sess.get = MagicMock(side_effect=_slow_get)
    sess.__aenter__ = AsyncMock(return_value=sess)
    sess.__aexit__ = AsyncMock(return_value=False)

    # First verify raw _fetch_search returns partial (<3/3) when pipeline just consumed a slot
    async def _run_raw():
        assert await limiter.acquire(priority=False) is True
        tracker: dict = {}
        with patch.object(github_search, "_SEARCH_LIMITER", limiter), \
             patch("app.services.github_search.aiohttp.ClientSession", return_value=sess):
            items = await github_search._fetch_search(
                "7d",
                limit=10,
                topics=[f"topic:t{i}" for i in range(12)],
                priority=True,
                deadline=time.monotonic() + (dash_router._LEADERBOARD_GITHUB_DEADLINE_SECS * scale),
                status_tracker=tracker,
            )
        return items, tracker

    raw_items, raw_tracker = asyncio.run(_run_raw())
    assert raw_tracker["total_batches"] == 3
    assert raw_tracker["completed_batches"] < 3 or raw_tracker["timed_out"] is True
    assert len(raw_items) < 3

    # Verify get_leaderboard returns 200 OK with Cache-Control: no-store and skips caching
    mini_app = FastAPI()
    mini_app.include_router(dash_router.router)
    empty_db = MagicMock()
    empty_db.bind = None
    empty_db.query.return_value.outerjoin.return_value.filter.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    empty_db.query.return_value.outerjoin.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    mini_app.dependency_overrides[dash_router.get_db] = lambda: empty_db

    orig_fetch = github_search._fetch_search

    async def _scaled_fetch(*args, deadline=None, **kwargs):
        return await orig_fetch(*args, deadline=time.monotonic() + (dash_router._LEADERBOARD_GITHUB_DEADLINE_SECS * scale), **kwargs)

    limiter2 = github_search.AsyncRateLimiter(rate_limit=1, period=min_interval)
    asyncio.run(limiter2.acquire(priority=False))

    client = TestClient(mini_app)
    with patch.object(dash_router, "_fetch_telemetry_meta", return_value=(datetime.now(timezone.utc).date(), None, None)), \
         patch.object(github_search, "_SEARCH_LIMITER", limiter2), \
         patch.object(github_search, "_fetch_search", side_effect=_scaled_fetch), \
         patch("app.services.github_search.aiohttp.ClientSession", return_value=sess):
        resp = client.get("/dashboard/leaderboard?period=7d&vertical=devtools&limit=10")

    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "no-store"
    assert resp.headers.get("x-fastapi-cache") == "BYPASS"
    assert expected_key not in backend._store
    assert 1 <= len(resp.json()["entries"]) < 3


def test_dashboard_leaderboard_end_to_end_deadline_preserves_cache_key_and_skips_partial_results():
    """
    Verify GET /dashboard/leaderboard:
      1. Uses the exact `fastapi-cache:dashboard:leaderboard:<p>:<c>:<v>:<l>` key format.
      2. Does NOT write partial GitHub fallback responses to cache (`Cache-Control: no-store`).
      3. DOES write complete (3/3) GitHub fallback responses to cache for 180s.
    """
    from app.routers import dashboard as dash_router
    from fastapi_cache import FastAPICache
    from fastapi_cache.backends.inmemory import InMemoryBackend

    backend = InMemoryBackend()
    backend._store.clear()
    FastAPICache.init(backend, prefix=FastAPICache.get_prefix() or "fastapi-cache-test")
    active_prefix = FastAPICache.get_prefix()

    # Confirm exact key format unchanged (uses active FastAPICache prefix)
    expected_key = dash_router._leaderboard_cache_key_builder(
        dash_router.get_leaderboard,
        f"{active_prefix}:dashboard",
        kwargs={"period": "7d", "category": None, "vertical": "devtools", "limit": 10},
    )
    assert expected_key == f"{active_prefix}:dashboard:leaderboard:7d:all:devtools:10"

    mini_app = FastAPI()
    mini_app.include_router(dash_router.router)

    # Mock empty DB query so get_leaderboard hits GitHub fallback
    empty_db = MagicMock()
    empty_db.bind = None
    empty_db.query.return_value.outerjoin.return_value.filter.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    empty_db.query.return_value.outerjoin.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
    mini_app.dependency_overrides[dash_router.get_db] = lambda: empty_db

    sample_repo = {
        "full_name": "org/demo",
        "stargazers_count": 500,
        "forks_count": 50,
        "open_issues_count": 5,
        "description": "Demo repo",
        "language": "Python",
        "topics": ["devtools"],
        "created_at": "2026-01-01T00:00:00Z",
        "pushed_at": "2026-12-28T00:00:00Z",
    }

    async def _partial_search(period, limit=30, category_filter=None, vertical="ai_ml", priority=False, deadline=None, status_tracker=None):
        assert priority is True
        assert deadline is not None
        if status_tracker is not None:
            status_tracker.update({
                "total_batches": 3,
                "completed_batches": 2,
                "timed_out": True,
                "rate_limited": False,
                "errors": 0,
            })
        return [sample_repo]

    async def _complete_search(period, limit=30, category_filter=None, vertical="ai_ml", priority=False, deadline=None, status_tracker=None):
        if status_tracker is not None:
            status_tracker.update({
                "total_batches": 3,
                "completed_batches": 3,
                "timed_out": False,
                "rate_limited": False,
                "errors": 0,
            })
        return [sample_repo]

    client = TestClient(mini_app)
    with patch.object(dash_router, "_fetch_telemetry_meta", return_value=(datetime.now(timezone.utc).date(), None, None)), \
         patch.object(github_search, "search_top_repos", side_effect=_partial_search):
        resp_partial = client.get("/dashboard/leaderboard?period=7d&vertical=devtools&limit=10")
    assert resp_partial.status_code == 200
    assert resp_partial.headers.get("cache-control") == "no-store"
    assert resp_partial.headers.get("x-fastapi-cache") == "BYPASS"
    assert asyncio.run(backend.get(expected_key)) is None

    with patch.object(dash_router, "_fetch_telemetry_meta", return_value=(datetime.now(timezone.utc).date(), None, None)), \
         patch.object(github_search, "search_top_repos", side_effect=_complete_search):
        resp_full = client.get("/dashboard/leaderboard?period=7d&vertical=devtools&limit=10")
    assert resp_full.status_code == 200
    assert resp_full.headers.get("cache-control") == "max-age=180"
    assert resp_full.headers.get("x-fastapi-cache") == "MISS"
    assert expected_key in backend._store, f"Expected {expected_key}, store keys={list(backend._store.keys())}"
    assert asyncio.run(backend.get(expected_key)) is not None

    # Subsequent request must be a cache HIT
    with patch.object(dash_router, "_fetch_telemetry_meta", return_value=(datetime.now(timezone.utc).date(), None, None)), \
         patch.object(github_search, "search_top_repos", side_effect=AssertionError("Should serve from cache")):
        resp_hit = client.get("/dashboard/leaderboard?period=7d&vertical=devtools&limit=10")
    assert resp_hit.status_code == 200
    assert resp_hit.headers.get("x-fastapi-cache") == "HIT"


def test_full_search_interval_3h45m_triggers_on_4h_cron_boundary():
    """
    A full discovery run finishes ~7.5m after a 4-hour cron trigger, stamping
    `last_seen_trending` at T+7.5m. With `FULL_SEARCH_INTERVAL = 3h45m`:
      - Next 2h cron (elapsed = 1h52.5m) -> lean mode (`False`).
      - Next 4h cron (elapsed = 3h52.5m) -> full mode (`True`) — does NOT drift past!
    """
    from app.services import ingestion

    t0_cron = datetime(2026, 12, 29, 8, 0, 0)
    last_stamped = t0_cron + timedelta(minutes=7, seconds=30)

    mock_row = MagicMock()
    mock_row.last_seen_trending = last_stamped
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = mock_row

    with patch.object(ingestion, "SessionLocal", return_value=mock_db):
        should_2h, rem_2h = ingestion._get_discovery_cooldown_sync(t0_cron + timedelta(hours=2))
        should_4h, _ = ingestion._get_discovery_cooldown_sync(t0_cron + timedelta(hours=4))

    assert should_2h is False
    assert timedelta(hours=1, minutes=50) < rem_2h < timedelta(hours=2)
    assert should_4h is True
