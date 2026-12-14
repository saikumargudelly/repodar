# Repodar — Technical Design Document (TDD)

## 1. Deployment Topology

```mermaid
flowchart TB
    subgraph Client
        Browser[Browser / Next.js Client]
    end
    subgraph Vercel
        FE[Next.js 16 App Router + Clerk Middleware]
        OG["/api/og/* & /api/public-snapshot"]
    end
    subgraph GitHub Actions
        Cron["sync.yml (0 */2 * * *)"]
    end
    subgraph OCI Ubuntu VM
        RP[Nginx / Caddy TLS Reverse Proxy]
        UV["Uvicorn --workers 1 + jemalloc (127.0.0.1:8000)"]
        PL["run_pipeline.py (Subprocess + fcntl.flock)"]
        RD[(Redis 50 MiB allkeys-lru)]
        PG[(PostgreSQL + Materialized Views)]
    end

    Browser -->|HTTPS| FE
    FE -->|REST / SSE| RP
    Cron -->|POST /admin/run-all| RP
    RP -->|127.0.0.1:8000| UV
    UV -->|fastapi-cache2| RD
    UV -->|SQLAlchemy pool_size=2, max_overflow=2| PG
    UV -->|create_subprocess_exec| PL
    PL -->|Writes + MV Refresh| PG
    PL -->|Cache Invalidation| RD
```

- **Frontend (Vercel):** Next.js 16 + React 19 + TanStack Query 5. `frontend/middleware.ts` enforces Clerk authentication on protected routes while bypassing `/api/og/*`, `/api/public-snapshot/*`, and public discovery routes.
- **Backend (OCI Ubuntu VM):** Single-worker Uvicorn (`backend/Procfile`: `--host 127.0.0.1 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}"`) behind Nginx or Caddy with `proxy_buffering off` / `flush_interval -1` for SSE streaming, and `jemalloc` preloaded via systemd to curb glibc arena fragmentation.
- **Database (PostgreSQL):** Connection pool tuned via `DB_POOL_SIZE=2`, `DB_MAX_OVERFLOW=2`, `DB_POOL_RECYCLE=1800`, `DB_POOL_TIMEOUT=15`, `pool_pre_ping=True`. Local development defaults to SQLite (`WAL` mode with `DELETE` fallback).
- **Cache (Redis):** Enforced `maxmemory 52428800` (50 MiB) and `maxmemory-policy allkeys-lru` on startup (`backend/app/main.py`).

---

## 2. Pipeline Subprocess Isolation & Execution Flow

### 2.1 Locking & Isolation (`backend/run_pipeline.py`)
- `run_pipeline.py` executes `_run_pipeline_sync` as a standalone OS process guarded by `fcntl.flock(LOCK_EX | LOCK_NB)` on `/tmp/repodar_pipeline.lock`.
- `GET/POST /admin/run-all-stream` (`backend/app/routers/admin.py`) spawns `run_pipeline.py` via `asyncio.create_subprocess_exec`, streaming stdout over SSE (`text/event-stream`) or detaching in the background when `stream=False`.
- `POST /admin/run-all` and `POST /admin/run-all-sync` run `_run_pipeline_sync` in-process guarded by `pipeline_lock` (`asyncio.Lock`) and `ThreadPoolExecutor(max_workers=3)` (`backend/app/utils/executor.py`).
- `ENABLE_IN_APP_SCHEDULER` defaults to `false`; production scheduling is handled by `.github/workflows/sync.yml` every 2 hours (`0 */2 * * *`).

### 2.2 Canonical 12-Phase Pipeline (`_run_pipeline_sync` in `backend/app/main.py`)
1. **Phase 0 — Deduplication:** Case-insensitive slug merge (`deduplicate_repositories_logic`).
2. **Phase 1 — Ingestion (`run_daily_ingestion`):** Auto-discovery (`DISCOVERY_SEARCHES` across 1d/7d/30d + `STAR_THRESHOLD_SEARCHES` + `organization_intelligence`), stale repo deactivation (`STALE_DAYS=90`, `STALE_MIN_STARS_GUARD=500`), and incremental metric fetching.
3. **Phase 2 — Scoring (`run_daily_scoring`):** Chunked `SCORING_BATCH_SIZE=200` processing ordered by `Repository.id`, streaming 60-day `DailyMetric` scalar columns via `.yield_per(500)`, upserting `ComputedMetric` and `TrendAlert`, evaluating `AlertRule`s, writing `CategoryMetricDaily`, and calling `db.expunge_all()` after each batch commit.
4. **Phase 3 — LLM Explanations & Summaries:** `enrich_top_repos_with_explanations(20)` and `enrich_repos_with_summaries(30)`.
5. **Phase 4 — Releases:** `run_releases_pipeline(top_n=100)`.
6. **Phase 5 — Social Mentions:** `run_social_mentions_pipeline(top_n=50)`.
7. **Phase 6 — Commit Activity:** `run_commit_activity_pipeline(top_n=100)`.
8. **Phase 7 — Watchlist Alert Notifications:** `dispatch_pending_watchlist_alert_emails()`.
9. **Phase 8 — Weekly Snapshot:** `publish_weekly_snapshot()`.
10. **Phase 9 — Digest Emails:** `dispatch_digest_emails` (`daily` if UTC hour >= 9, `weekly` on Monday, `monthly` on 1st of month).
11. **Phase 10 — Materialized View Refresh (PostgreSQL):** `REFRESH MATERIALIZED VIEW CONCURRENTLY` for `mv_language_radar`, `mv_topic_momentum`, `mv_leaderboard`, `mv_org_health`.
12. **Phase 11 & 12 — Cache Invalidation & Edge Purge:** Clears in-process telemetry caches (`clear_telemetry_caches()`), `FastAPICache` namespaces (`repo`, `dashboard`, `recommendation`, `fork`, `feed`), and optional Cloudflare edge cache (`purge_cloudflare_cache()`).

---

## 3. Data Ingestion, Ecosystem & Multi-Layer Caching

- **GitHub Client (`backend/app/services/github_client.py`):** Uses batched GraphQL queries for stars, forks, watchers, open/closed issues, PRs, releases, languages, and topics, with REST fallback. Incremental delta fetching uses `since_map` (`last_fetched_at`) and HTTP `Link` header pagination (`per_page=1`) for contributor counts.
- **Ecosystem Intelligence (`backend/app/services/ecosystem.py`):** `EcosystemRelationshipBuilder.build_relationships` uses scalar column projections + `.yield_per(500)` to compute cosine topic similarity and adjacent-category companions without loading full `Repository` ORM objects. `EcosystemStrengthScorer.calculate_category_strength` uses SQL aggregates.
- **Multi-Layer Caching:**
  1. **Server (`fastapi-cache2`):** Redis (`50 MiB`, `allkeys-lru`) with endpoint TTLs from `60s` (`/dashboard/alerts`) to `21600s` (`/orgs`). If Redis ping fails (1.5s timeout), falls back to `BoundedInMemoryBackend(max_entries=256)` (`OrderedDict` LRU).
  2. **Edge/HTTP (`CacheControlMiddleware`):** Sets `Cache-Control: public, s-maxage=300` on `GET` requests to `/dashboard`, `/topics`, `/radar`, `/feed`, `/forecast` (and `/api/*` prefixed equivalents), excluding `/admin` and `/run-all-sync`.
  3. **Client (`frontend/lib/api.ts`):** 2-minute TTL in-memory `Map` (`MEMORY_CACHE_MAX_ENTRIES=128`) + `sessionStorage` cache for cacheable `GET` paths, auto-cleared on any non-`GET` mutation, plus in-flight `GET` request deduplication.

---

## 4. Rate Limiting, Backoff & LLM Fallback

- **API Rate Limiting:**
  - `slowapi` `Limiter(key_func=get_client_ip)` using `TRUSTED_PROXY_IPS` (`127.0.0.1,::1` default).
  - `APIKeyMiddleware` (`backend/app/middleware.py`) intercepts `/api/v1/*`, validates `X-API-Key` SHA-256 hash against `api_keys`, enforces daily tier limits, and injects `X-RateLimit-Limit` / `X-RateLimit-Remaining` headers.
- **GitHub Backoff:** `tenacity` `@retry` on `aiohttp.ClientError` / `asyncio.TimeoutError` (4 attempts, exponential wait `2^x`, min 4s, max 60s).
- **LLM Provider Chain (`backend/app/utils/llm_providers.py`):** Shared `httpx.AsyncClient` / `httpx.Client` (`TIMEOUT_SECONDS=20.0`) cycling through `LLM_PROVIDER_ORDER` (default `groq,gemini,cerebras`).

---

## 5. Auth & CORS Flow

- **Clerk JWT (`backend/app/auth.py`):** `get_current_user` extracts `Authorization: Bearer <token>`, rejects malformed tokens, and verifies `RS256` signatures against `CLERK_JWKS_URL` (`PyJWKClient`, cached `CLERK_JWKS_CACHE_TTL=300`s). Frontend `useAuthSession` (`frontend/lib/useAuthSession.ts`) refreshes the Clerk token every 40s.
- **Admin Auth (`backend/app/routers/admin.py`):** `require_admin_key` checks `X-Admin-Key` against `ADMIN_SECRET_KEY` (fail-secure HTTP 503 if unset) or an active `enterprise`-tier `ApiKey`.
- **CORS (`backend/app/main.py`):** Explicit `allowed_origins` (or `ALLOWED_ORIGINS` env) + `ALLOWED_ORIGIN_REGEX` (`https://repodar.*\.vercel\.app`), `allow_credentials=True`, explicit header allowlist (`Content-Type`, `Authorization`, `X-API-Key`, `X-Admin-Key`, `X-Clerk-User-Id`, `X-User-Id`).

---

## 6. Observability

- **RSS Memory (`backend/app/main.py`):** `_current_rss_mib()` reads `/proc/self/statm` (pages × `SC_PAGE_SIZE`) on Linux and falls back to `resource.getrusage(RUSAGE_SELF).ru_maxrss` peak. `_PIPELINE_STATS` tracks `rss_before_mib`, `rss_after_ingestion_mib`, `rss_after_scoring_mib`, `rss_after_pipeline_mib`, and phase elapsed seconds.
- **Route-Template Metrics (`backend/app/middleware.py`, `backend/app/metrics.py`):** `LoggingMiddleware` records latencies keyed by `getattr(scope.get("route"), "path", None) or "__unmatched__"`, capped at 100 samples per route, and logs `[SLOW REQUEST]` for requests > 2.0s.
- **Admin Telemetry Endpoints:**
  - `GET /admin/system-metrics`: Current/peak RSS, DB pool utilization, Redis `used_memory` / `maxmemory` / policy, and `_PIPELINE_STATS` (including `_revert_signal: "REVERT_PHASE2"` if `scoring_rss_delta_mib > 200`).
  - `GET /admin/runtime-health`: Pipeline stage/lock status, `ThreadPoolExecutor` stats, DB pool, `psutil` CPU/RAM/swap, worker count, and uptime.
  - `GET /admin/metrics`: `BackendMetrics.get_summary()`.
- **Logs:** `RotatingFileHandler("./pipeline.log", maxBytes=10_000_000, backupCount=3)`.

---

## 7. Known Tech Debt & Operational Runbook

### Known Tech Debt
- Unmounted model groups (`research_*` tables in `backend/app/models/research.py` and `a2a_*` tables in `backend/app/models/a2a_service.py`) remain in `Base.metadata` without active routers in `main.py`.
- `Makefile` still contains legacy `celery` targets (`worker`, `beat`, `flower`) despite `celery` being replaced by `run_pipeline.py` + GitHub Actions `sync.yml`.

### Operational Runbook
- **Check service & cache health:** `GET /health` (returns `db`, `redis` backend class; HTTP 503 if DB fails).
- **Check memory & pipeline regression:** `GET /admin/system-metrics` with `X-Admin-Key`; verify `rss_current_mib`, `redis.backend == "RedisBackend"`, and `_revert_signal == "OK"`.
- **Manual pipeline run (isolated):**
  ```bash
  cd backend && .venv/bin/python run_pipeline.py
  ```
- **Clear stale pipeline lock (only if process confirmed dead):** `rm -f /tmp/repodar_pipeline.lock` after verifying no `run_pipeline.py` PID is running.
- **Apply migrations:** `cd backend && .venv/bin/alembic upgrade head` (also runs automatically in `backend/Procfile` `release:` phase).
