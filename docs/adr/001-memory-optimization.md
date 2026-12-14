# ADR-001: Backend Memory Optimization & Worker Topology

**Status:** Accepted / Implemented (`9f98644`)  
**Date:** 2026-12-14  
**Scope:** Architectural design and implementation for `repodar` FastAPI backend (`backend/`)  

## 1. Context

Observed production telemetry on the OCI Ubuntu VM (`uvicorn` backend service):
- Steady-state RSS after restart was `27.1M`, but **peak RAM reached `708.8M`** alongside **`937.2M` swap peak** (~1.64 GiB combined peak memory).
- Uvicorn parent PID logged `Waiting for child process` followed by `Child process died` 24 seconds after startup under multi-worker memory pressure.

Code inspection of `backend/` identified six root causes of high peak RSS and multi-process memory amplification:
1. **Multi-worker duplication (`backend/Procfile`, `backend/app/main.py`):** Running `uvicorn ... --workers 3` (or `--reload` in production) spawned multiple Python processes, each running `lifespan` independently:
   - Each worker initialized its own SQLAlchemy pool (`pool_size=2, max_overflow=2` in `backend/app/database.py`), its own `ThreadPoolExecutor(max_workers=3)` (`backend/app/utils/executor.py`), and if `ENABLE_IN_APP_SCHEDULER=true`, its own `AsyncIOScheduler`.
   - `pipeline_lock` (`backend/app/utils/lock.py`) and `_INGESTION_LOCK` (`backend/app/services/ingestion.py`) were **in-process** `asyncio.Lock`s, allowing multiple workers to execute the full pipeline concurrently.
   - If Redis failed its 1.5s ping (`backend/app/main.py`), every worker fell back to an unbounded `InMemoryBackend()` without `maxmemory` or LRU eviction.
2. **Scoring heap materialization (`backend/app/services/scoring.py`):** `run_daily_scoring` materialized 60 days of `DailyMetric` rows for all active repos into `metrics_by_repo` alongside full `ComputedMetric` ORM objects in `existing_today_map` and `prev_cms`, without `db.expunge_all()` between batch commits.
3. **Ingestion full-table ORM loads (`backend/app/services/ingestion.py`):** `_persist_daily_metrics_sync`, `deactivate_stale_repos`, and `_enrich_contributors_and_forks` buffered ORM objects and payloads in RAM.
4. **Request-path full-ORM loads (`backend/app/services/ecosystem.py`):** `EcosystemRelationshipBuilder.build_relationships` and `EcosystemStrengthScorer.calculate_category_strength` executed `db.query(Repository).filter(Repository.is_active == True).all()`, loading every active `Repository` row (including large JSON/TEXT columns) on live API requests.
5. **Unbounded per-path metrics (`backend/app/metrics.py`, `backend/app/middleware.py`):** `BackendMetrics.record_latency` keyed `api_latencies` by raw URL path (`scope["path"]`) rather than the FastAPI route template, creating an unbounded dictionary under 404/scanner probes.
6. **Misleading RSS telemetry (`backend/app/main.py`, `backend/app/routers/admin.py`):** `resource.getrusage(RUSAGE_SELF).ru_maxrss` reports **lifetime peak RSS**, not current RSS, masking whether memory was reclaimed after `gc.collect()`.

---

## 2. Decision

Adopt and implement a **4-part memory optimization architecture** (implemented in commit `9f98644` and `7834bfc`):
1. **Separate API serving from pipeline execution:** Run a single lean async Uvicorn API worker (`--workers 1` in `backend/Procfile` with `jemalloc` preloaded in production systemd) and `ENABLE_IN_APP_SCHEDULER=false`. Isolate streaming/CLI pipeline runs via `backend/run_pipeline.py` (invoked directly or as an isolated subprocess by `/admin/run-all-stream`), guarded by an OS-level `fcntl.flock` lock on `/tmp/repodar_pipeline.lock`.
2. **Chunked/streaming pipeline execution:** In `backend/app/services/scoring.py`, process active repositories in `SCORING_BATCH_SIZE = 200` chunks ordered by `Repository.id`, stream `DailyMetric` scalar columns with `.yield_per(500)`, and call `db.expunge_all()` after each batch commit.
3. **Eliminate full-ORM `.all()` loads on API endpoints:** In `backend/app/services/ecosystem.py`, replace full `Repository` ORM `.all()` loads with scalar column projections + `.yield_per(500)` in `build_relationships` and SQL aggregates in `calculate_category_strength`.
4. **Bound all in-process state & fix observability:**
   - Key `BackendMetrics.api_latencies` by matched FastAPI route template (`getattr(route, "path", None) or "__unmatched__"`) and cap each route at 100 samples (`backend/app/middleware.py`, `backend/app/metrics.py`).
   - Enforce Redis `maxmemory 52428800` (50 MiB) + `allkeys-lru` on startup, and replace the unbounded `InMemoryBackend` fallback with `BoundedInMemoryBackend(max_entries=256)` (`backend/app/main.py`).
   - Add `_current_rss_mib()` reading `/proc/self/statm` on Linux alongside `ru_maxrss` peak, and expose both in `GET /admin/system-metrics`.

---

## 3. Architecture & System Boundaries

### 3.1 Process & Service Boundaries
- **API Worker (`uvicorn --workers 1`):** Handles HTTP requests only (`ENABLE_IN_APP_SCHEDULER=false`). Shares Redis (`50 MiB`, `allkeys-lru`).
- **Pipeline Runner (`run_pipeline.py`):** Executes `_run_pipeline_sync` (`deduplication` → `ingestion` → `scoring` → `enrichment` → `releases` → `social_mentions` → `commit_activity` → `notifications` → `snapshots` → `digests` → `MV refresh` → `cache invalidation` → `Cloudflare purge`) in a dedicated process guarded by `fcntl.flock("/tmp/repodar_pipeline.lock")`. Isolating it from the API worker prevents pipeline memory spikes from affecting request-serving pages.
- **Database Boundary:** PostgreSQL remains the source of truth; materialized views (`mv_language_radar`, `mv_topic_momentum`, `mv_leaderboard`, `mv_org_health`) and composite indexes (`j1k2l3m4n5o6`) handle cross-repo analytics.

### 3.2 Data & State Ownership
- **Cache:** Redis owns API response caching (`FastAPICache`). When Redis is unavailable, `BoundedInMemoryBackend(max_entries=256)` caps in-process fallback entries.
- **Metrics (`BackendMetrics`):** Owns in-process request counters/latencies, keyed strictly by FastAPI route template (`__unmatched__` for 404s) and bounded to 100 samples per route.
- **SQLAlchemy Session:** Short-lived per-batch in `run_daily_scoring`; `db.commit()` followed by `db.expunge_all()` releases ORM identity-map references immediately.

### 3.3 Concurrency & Race Conditions
- `run_pipeline.py` and `/admin/run-all-stream` enforce mutual exclusion across processes via `fcntl.flock(LOCK_EX | LOCK_NB)` on `/tmp/repodar_pipeline.lock`.
- In-app `/admin/run-all` and `/admin/run-all-sync` remain guarded by `pipeline_lock` (`asyncio.Lock`).
- In `scoring.py`, chunking by `repo_id` batches (200 repos per batch) is safe because each repo's `ComputedMetric` and `TrendAlert` depend only on that repo's own 60-day `DailyMetric` window and previous `ComputedMetric`.

### 3.4 Security & Trust Boundaries
- **Untrusted URL paths:** `LoggingMiddleware` passes `getattr(scope.get("route"), "path", None) or "__unmatched__"` to `BackendMetrics.record_latency`, preventing 404/scanner memory exhaustion.

---

## 4. Failure Modes & Resource Budgets

| Resource | Pre-Optimization Observed | Target Budget |
| --- | --- | --- |
| API Worker RSS (steady / peak) | `27.1 MiB` steady / `708.8 MiB` RSS + `937.2 MiB` swap peak | **≤ 120 MiB** per API worker, **0 B swap** |
| Scoring Pipeline Peak Delta | ~100–200+ MiB (`metrics_by_repo` + ORM maps) | **≤ 20 MiB** (`SCORING_BATCH_SIZE=200` + `expunge_all()`, `_revert_signal` if `> 200 MiB`) |
| `BackendMetrics.api_latencies` | Unbounded keys (raw URLs) | Bounded to route templates + `__unmatched__` (100 samples/key) |
| Redis Cache | Uncapped in-memory fallback | `50 MiB` (`allkeys-lru`) in Redis; `256` entries max in `BoundedInMemoryBackend` |
| `uvicorn` Workers | 3 (`Procfile`) / child died in systemd | **1** API worker (`--workers 1`) + isolated `run_pipeline.py` subprocess |

---

## 5. Rejected Alternatives

1. **Increase VM RAM / Swap & Keep Current Architecture**
   - *Rejected:* Masks unbounded leaks (`BackendMetrics.api_latencies` by raw path, `InMemoryBackend` fallback, multi-worker duplicate schedulers) and keeps swap thrashing, which degrades p99 API latency.
2. **Use `multiprocessing` / `ProcessPoolExecutor` Inside API Workers for Scoring**
   - *Rejected:* Forking/spawning Python worker processes from Uvicorn workers duplicates interpreter + SQLAlchemy + model imports (~50–100 MiB each) and risks inheriting open DB sockets/SSL state across `fork()`.
3. **Keep `metrics_by_repo` in RAM Using `slots=True` Dataclasses or NumPy Arrays**
   - *Rejected:* Reduces per-row overhead by ~3–4×, but still scales linearly `O(repos × 60 days)` in RAM forever as the repository catalog grows. Chunking by `repo_id` (200 repos at a time) makes scoring memory **`O(1)`** with respect to total repo count.

---

## 6. Verification & Operational Follow-Up

1. **Implemented in `9f98644` & verified by `backend/tests/test_memory_optimizations.py`:**
   - Single-worker `backend/Procfile`, `run_pipeline.py` `fcntl.flock` + `/admin/run-all-stream` subprocess isolation, `SCORING_BATCH_SIZE = 200` + `db.expunge_all()`, `BoundedInMemoryBackend(max_entries=256)`, Redis `50 MiB allkeys-lru`, route-template `BackendMetrics`, and `/proc/self/statm` RSS telemetry in `/admin/system-metrics`.
2. **Production VM configuration:**
   - Ensure `/etc/systemd/system/` service unit runs `--workers 1` with `LD_PRELOAD` for `jemalloc` (per deployment runbook in [TECHNICAL_DESIGN.md](../TECHNICAL_DESIGN.md)), `ENABLE_IN_APP_SCHEDULER=false`, and Redis running locally on `REDIS_URL`.
3. **Post-deploy verification:**
   - Inspect `GET /admin/system-metrics` before and after pipeline runs to confirm `scoring_rss_delta_mib <= 200` (`_revert_signal == "OK"`) and `redis.backend == "RedisBackend"`.
