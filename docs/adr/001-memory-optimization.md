# ADR-001: Backend Memory Optimization & Worker Topology

**Status:** Proposed  
**Date:** 2026-12-14  
**Scope:** Read-only architectural design for `repodar` FastAPI backend (`backend/`)  

## 1. Context

Observed production telemetry on `repodar-frontend.service` (`uvicorn`):
- Steady-state RSS after restart: `27.1M`, but **peak RAM reached `708.8M`** alongside **`937.2M` swap peak** (~1.64 GiB combined peak memory).
- Uvicorn parent PID `1118677` logged `Waiting for child process [1118684]` followed by `Child process [1118684] died` 24 seconds after startup.

Code inspection of `backend/` reveals the root causes of high peak RSS and multi-process memory amplification:
1. **Multi-worker duplication (`backend/Procfile:2`, `backend/app/main.py:356-475`):** Running `uvicorn ... --workers 3` (or `--reload` in production) spawns multiple Python processes, each running `lifespan` independently:
   - Each worker initializes its own SQLAlchemy pool (`pool_size=2, max_overflow=2` in `backend/app/database.py:64-65`), its own `ThreadPoolExecutor(max_workers=3)` (`backend/app/utils/executor.py:10`), and if `ENABLE_IN_APP_SCHEDULER=true`, its own `AsyncIOScheduler` (`backend/app/main.py:433-435`).
   - `pipeline_lock` (`backend/app/utils/lock.py`) and `_INGESTION_LOCK` (`backend/app/services/ingestion.py:826`) are **in-process** `asyncio.Lock`s, so multiple workers can execute the full pipeline concurrently.
   - If Redis fails its 1.5s ping (`backend/app/main.py:450`), every worker falls back to `InMemoryBackend()` (`backend/app/main.py:465-470`), which has no `maxmemory` or LRU eviction cap and duplicates cached payloads per worker.
2. **Scoring heap materialization (`backend/app/services/scoring.py:843-932, 1016-1063`):** Although Phase 2 added column projection and `yield_per(500)`, `run_daily_scoring` still materializes all 60 days of `DailyMetric` rows for all active repos into `metrics_by_repo: defaultdict(list)` of 14-key Python `dict`s (`lines 869-893`), plus full `ComputedMetric` ORM objects in `existing_today_map` (`lines 843-846`) and `prev_cms` (`lines 921-932`), without `db.expunge_all()` between batch commits (`line 1016`).
3. **Ingestion full-table ORM loads (`backend/app/services/ingestion.py:309-345, 790-800, 862, 921-930`):** `_persist_daily_metrics_sync` loads all today's and previous-day `DailyMetric` ORM objects into RAM; `deactivate_stale_repos` loads full `Repository` ORM objects (with JSONB/TEXT columns) just to log and collect IDs; `_enrich_contributors_and_forks` buffers all fetched contributor/fork payloads in `fetched_data` before persisting.
4. **Request-path full-ORM loads (`backend/app/services/ecosystem.py:895-898, 988-991`):** `EcosystemRelationshipBuilder.build_relationships` and `EcosystemStrengthScorer.calculate_category_strength` execute `db.query(Repository).filter(Repository.is_active == True).all()`, loading every active `Repository` row (including `commit_activity_json`, `ecosystem_data_json`, `tech_stack_json`, `dependencies_json`) on live API requests.
5. **Unbounded per-path metrics (`backend/app/metrics.py:10, 29-35`, `backend/app/middleware.py:54`):** `BackendMetrics.record_latency(scope["path"], duration_ms)` keys `api_latencies` by the raw URL path rather than the route template, creating an unbounded dictionary under normal traffic or 404/scanner probes.
6. **Misleading RSS telemetry (`backend/app/main.py:72-79`, `backend/app/routers/admin.py:931-935`):** `resource.getrusage(RUSAGE_SELF).ru_maxrss` reports **lifetime peak RSS**, not current RSS, masking whether memory was actually reclaimed after `gc.collect()`.

---

## 2. Decision

Adopt a **4-part memory optimization architecture**:
1. **Separate API serving from pipeline execution** (1–2 lean async Uvicorn API workers with `ENABLE_IN_APP_SCHEDULER=false`; run scheduled pipelines in a dedicated single-process runner or one-shot CLI `run_pipeline.py` / systemd timer, or enforce a cross-process lock if in-app).
2. **Chunked/streaming pipeline execution** in `scoring.py` and `ingestion.py` using scalar column projections, `repo_id`-ordered streaming (`itertools.groupby` / fixed-size repo ID chunks of 100–200), and `db.expunge_all()` after each batch commit.
3. **Eliminate full-ORM `.all()` loads on API endpoints** in `ecosystem.py` (project only needed scalar/topic columns or use SQL aggregates).
4. **Bound all in-process state & fix observability**: key `BackendMetrics.api_latencies` by route template (or cap total keys with LRU/fixed-size dict), fail-fast or bound `InMemoryBackend` fallback, and read `/proc/self/statm` (or `psutil.Process().memory_info().rss`) for current RSS alongside `ru_maxrss` peak.

---

## 3. Architecture & System Boundaries

### 3.1 Process & Service Boundaries
- **API Workers (`uvicorn`):** Handle HTTP requests only (`ENABLE_IN_APP_SCHEDULER=false`). Stateless; share Redis (`maxmemory 50 MiB`, `allkeys-lru` already configured in `backend/app/main.py:456-457`).
- **Pipeline Runner (single process):** Executes `_run_pipeline_sync` (`ingestion` → `scoring` → `enrichment` → `MV refresh` → `cache invalidation`). Isolating it from API workers prevents a 100+ MiB pipeline spike from OOM-killing an API worker or swapping out request-serving pages.
- **Database Boundary:** PostgreSQL remains the source of truth; materialized views (`mv_language_radar`, `mv_topic_momentum`, `mv_leaderboard`, `mv_org_health`) and SQL aggregates handle cross-repo analytics instead of Python-side ORM scans.

### 3.2 Data & State Ownership
- **Cache:** Redis owns API response caching (`FastAPICache`). If Redis is unavailable, `InMemoryBackend` must either be disabled (`APP_ENV=production`) or wrapped with a bounded LRU/max-entries cap so cache memory cannot grow unbounded per worker.
- **Metrics (`BackendMetrics`):** Owns in-process request counters/latencies, keyed strictly by FastAPI route template (`scope["route"].path` when matched, `"__unmatched__"` for 404s) and bounded to the last 100 samples per route.
- **SQLAlchemy Session:** Short-lived per-batch in pipelines; `db.commit()` followed by `db.expunge_all()` releases ORM identity-map references immediately.

### 3.3 Concurrency & Race Conditions
- Currently, `pipeline_lock` (`asyncio.Lock`) and `_INGESTION_LOCK` only protect within a single process. Moving the scheduler to a single dedicated runner (or guarding with a PostgreSQL advisory lock `pg_try_advisory_lock`) eliminates duplicate concurrent runs across workers.
- In `scoring.py`, chunking by `repo_id` batches (e.g., 200 repos per batch) is safe because each repo's `ComputedMetric` and `TrendAlert` depend only on that repo's own 60-day `DailyMetric` window and previous `ComputedMetric`. (`_create_new_breakout_alerts` and `_write_category_metrics_cache` run once after all repo batches commit.)

### 3.4 Security & Trust Boundaries
- **Untrusted URL paths:** `LoggingMiddleware` (`backend/app/middleware.py:54`) passes raw `scope["path"]` to `BackendMetrics.record_latency`. An attacker or scanner sending randomized 404 URLs can grow `BackendMetrics.api_latencies` without bound. Grouping unmatched routes under `"__unmatched__"` closes this memory-exhaustion vector.
- **HTTP client reuse:** Routers/services creating `aiohttp.ClientSession()` per call should share a lifespan-managed session (or bounded connector) to avoid per-request socket/SSL context allocations.

---

## 4. Failure Modes & Resource Budgets

| Resource | Current Observed | Target Budget |
|---|---|---|
| API Worker RSS (steady) | ~27–400 MiB (1.64 GiB peak w/ swap) | **≤ 120 MiB** per API worker, **0 B swap** |
| Scoring Pipeline Peak Delta | ~100–200+ MiB (`metrics_by_repo` + ORM maps) | **≤ 20 MiB** (`chunk_size=200` + `expunge_all()`) |
| `BackendMetrics.api_latencies` | Unbounded keys (raw URLs) | **≤ 100 keys** (route templates + `__unmatched__`) |
| Redis Cache | 50 MiB cap (`allkeys-lru`) | 50 MiB (unchanged); **0 MiB** in-process fallback in prod |
| `uvicorn` Workers | 3 (`Procfile`) / child died in systemd | **1–2** API workers + 1 dedicated pipeline timer/worker |

**Failure Modes:**
- *Redis down at startup:* With bounded/disabled `InMemoryBackend` in production, requests fall through to PostgreSQL (slower, but no OOM cascade across workers).
- *Chunked scoring mid-run failure:* Each 200-repo batch commits idempotently (`existing_today_map` upsert); a crash only requires re-running from the failed/remaining repos without holding 147k rows in RAM.

---

## 5. Rejected Alternatives

1. **Increase VM RAM / Swap & Keep Current Architecture**
   - *Rejected:* Masks unbounded leaks (`BackendMetrics.api_latencies` by raw path, `InMemoryBackend` fallback, multi-worker duplicate schedulers) and keeps swap thrashing, which degrades p99 API latency.
   - *Invalidating assumption:* Only viable if traffic/repo count were static and cost of larger instances were irrelevant.

2. **Use `multiprocessing` / `ProcessPoolExecutor` Inside API Workers for Scoring**
   - *Rejected:* Forking/spawning Python worker processes from Uvicorn workers duplicates interpreter + SQLAlchemy + model imports (~50–100 MiB each) and risks inheriting open DB sockets/SSL state across `fork()`.
   - *Invalidating assumption:* Would only make sense if scoring were heavily CPU-bound on pure Python math rather than DB-bound + light arithmetic.

3. **Keep `metrics_by_repo` in RAM Using `slots=True` Dataclasses or NumPy Arrays**
   - *Rejected:* Reduces per-row overhead by ~3–4×, but still scales linearly `O(repos × 60 days)` in RAM forever as the repository catalog grows. Chunking by `repo_id` (200 repos at a time) makes scoring memory **`O(1)`** with respect to total repo count.
   - *Invalidating assumption:* Would be reconsidered if cross-repo normalization were required inside the per-repo scoring loop (currently it is not).

---

## 6. Open Decisions

1. **Systemd service configuration:** Inspect `/etc/systemd/system/repodar-frontend.service` (and `override.conf`) on `68.233.98.17` to confirm `--workers` / `--reload` flags and `MemoryMax` limit that caused child PID `1118684` to die.
2. **Scheduler placement:** Confirm whether production runs `ENABLE_IN_APP_SCHEDULER=true` or triggers `/admin/run-all` via GitHub Actions / cron.
3. **Redis availability in production:** Confirm whether Redis is running on the Ubuntu host or if the app is currently hitting the `InMemoryBackend` fallback.
