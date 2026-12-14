# Repodar

**Real-time GitHub ecosystem radar — surface breakout open-source projects before they go viral.**

Repodar continuously discovers, ingests, and scores open-source repositories across AI/ML, DevTools, Web & Mobile, Data & Infra, Security, and OSS Tools. It pairs daily momentum and sustainability scoring with natural-language search, ecosystem relationship mapping, watchlists, and scheduled digests.

- **Live Frontend:** `https://repodar.vercel.app` (also `https://repodar.io`)
- **Documentation:**
  - [Product Specification (PRD + FDD)](./docs/PRODUCT_SPEC.md)
  - [Technical Design Document (TDD)](./docs/TECHNICAL_DESIGN.md)
  - [Entity Relationship Diagram (ERD)](./docs/ERD.md)
  - [ADR-001: Backend Memory Optimization & Worker Topology](./docs/adr/001-memory-optimization.md)

---

## Architecture

```mermaid
flowchart LR
    U[Browser / Client] -->|HTTPS| V[Vercel Next.js 16 Frontend]
    U -->|Clerk JWT| C[Clerk Auth / JWKS]
    V -->|REST / SSE| P[OCI Reverse Proxy]
    GHA[GitHub Actions sync.yml] -->|X-Admin-Key /admin/run-all| P
    P -->|127.0.0.1:8000| API[FastAPI Single-Worker Uvicorn + jemalloc]
    API -->|Cache| R[(Redis 50 MiB allkeys-lru)]
    API -->|SQLAlchemy Pool| PG[(PostgreSQL + Materialized Views)]
    API -->|Subprocess + flock| PL[run_pipeline.py]
    PL -->|GraphQL + REST| GH[GitHub API / Trending]
    PL -->|Fallback Chain| LLM[Groq / Gemini / Cerebras]
    PL -->|Alerts & Digests| RS[Resend Email + Webhooks]
    PL -->|Writes| PG
```

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | Next.js 16, React 19, TypeScript 5, Tailwind CSS 4, TanStack Query 5, Recharts 3, Clerk (`@clerk/nextjs`) |
| **Backend** | Python 3.11+, FastAPI, Uvicorn (single-worker + `jemalloc`), SQLAlchemy 2.0, Alembic, Pydantic v2, `slowapi` |
| **Database & Cache** | PostgreSQL (production with GIN indexes & materialized views) / SQLite (local), Redis (`fastapi-cache2`, 50 MiB `allkeys-lru` with bounded in-memory fallback) |
| **AI / LLM** | Multi-provider fallback chain (`groq`, `gemini`, `cerebras` via `LLM_PROVIDER_ORDER`) |
| **Integrations** | GitHub GraphQL & REST APIs, Clerk JWKS (`RS256`), Resend (digest & alert emails), Cloudflare cache purge (optional) |
| **Deployment** | Vercel (Frontend) · OCI Ubuntu VM behind Nginx/Caddy (Backend + PostgreSQL + Redis) · GitHub Actions (`sync.yml` every 2h) |

---

## Local Development Setup

### Prerequisites

- **Python 3.11+**
- **Node.js 20+** and **npm**
- **GitHub Personal Access Token** (`GITHUB_TOKEN`)
- **LLM API Key** (`GROQ_API_KEY`, `GEMINI_API_KEY`, or `CEREBRAS_API_KEY`)
- **Clerk** publishable/secret keys & JWKS URL (optional for public read-only routes; required for authenticated routes)

### 1. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Edit backend/.env with your local values (DATABASE_URL defaults to sqlite:///./repodar.db)
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Interactive OpenAPI docs are available at `http://localhost:8000/docs` when `APP_ENV=development` (disabled in production).

### 2. Frontend

```bash
cd frontend
npm install
# Create frontend/.env.local with NEXT_PUBLIC_API_URL=http://localhost:8000 (and Clerk keys if using auth)
npm run dev
```

Open `http://localhost:3000`.

---

## Environment Variables

### Backend (`backend/.env`)

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLAlchemy connection string (`sqlite:///./repodar.db` local, `postgresql+psycopg2://...` prod) |
| `REDIS_URL` | Redis connection URL (defaults to `redis://localhost:6379/0`; falls back to bounded in-memory cache) |
| `GITHUB_TOKEN` | GitHub PAT for GraphQL/REST ingestion and discovery |
| `ADMIN_SECRET_KEY` | Protects `/admin/*` and `/dashboard/debug-db`, `/dashboard/logs` via `X-Admin-Key` |
| `CLERK_JWKS_URL` | Clerk JWKS endpoint for `RS256` JWT verification |
| `CLERK_JWKS_CACHE_TTL` | In-process JWKS cache TTL in seconds (default `300`) |
| `CLERK_AUDIENCE` | Optional JWT audience verification |
| `LLM_PROVIDER_ORDER` | Comma-separated LLM fallback order (default `groq,gemini,cerebras`) |
| `GROQ_API_KEY` / `GROQ_MODEL` | Groq API key and model override |
| `GEMINI_API_KEY` / `GEMINI_MODEL` | Gemini API key and model override |
| `CEREBRAS_API_KEY` / `CEREBRAS_MODEL` | Cerebras API key and model override |
| `RESEND_API_KEY` | Resend API key for digest and watchlist alert emails |
| `RESEND_FROM_EMAIL` | Verified sender email address |
| `FRONTEND_URL` | Production/local frontend URL used in email links |
| `ALLOWED_ORIGINS` | Comma-separated CORS origin allowlist |
| `ALLOWED_ORIGIN_REGEX` | Regex for allowed CORS origins (default `https://repodar.*\.vercel\.app`) |
| `TRUSTED_PROXY_IPS` | Comma-separated proxy IPs for `get_client_ip` (default `127.0.0.1,::1`) |
| `ENABLE_IN_APP_SCHEDULER` | Enable in-process APScheduler (`false` by default; use `sync.yml` or `run_pipeline.py`) |
| `RUN_SEED_ON_STARTUP` | Run `seed_repos()` during FastAPI lifespan startup (`false` by default) |
| `APP_ENV` | `development` (enables `/docs`, `/redoc`) or `production` |
| `LOG_LEVEL` | Logging verbosity (default `INFO`) |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` / `DB_POOL_RECYCLE` / `DB_POOL_TIMEOUT` | PostgreSQL SQLAlchemy pool tuning (`2`, `2`, `1800`, `15` defaults) |
| `INGEST_BATCH_SIZE` | Ingestion batch size (default `100`) |
| `SPIKE_Z_THRESHOLD` / `SPIKE_MIN_HISTORY_DAYS` / `SPIKE_SUSTAINED_Z_THRESHOLD` | Anomaly detection thresholds (`1.8`, `7`, `1.5` defaults) |
| `CLOUDFLARE_ZONE_ID` / `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_API_KEY` / `CLOUDFLARE_EMAIL` | Optional Cloudflare edge cache purge post-pipeline |

### Frontend (`frontend/.env.local`)

| Variable | Purpose |
| --- | --- |
| `NEXT_PUBLIC_API_URL` | Backend base URL (defaults to `http://localhost:8000`) |
| `NEXT_PUBLIC_SITE_URL` | Canonical site URL for metadata/OG routes |
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` | Clerk publishable key (when unset, Clerk middleware is bypassed locally) |
| `CLERK_SECRET_KEY` | Clerk server-side secret key |

---

## Running Tests

```bash
cd backend
.venv/bin/pytest
```

Frontend linting:

```bash
cd frontend
npm run lint
```

---

## Running the Ingestion & Scoring Pipeline

Run the isolated CLI pipeline runner (guarded by `fcntl.flock` on `/tmp/repodar_pipeline.lock`):

```bash
cd backend
.venv/bin/python run_pipeline.py
# Optional: force full GitHub discovery regardless of interval
.venv/bin/python run_pipeline.py --force-discovery
```

In production, `.github/workflows/sync.yml` triggers `POST /admin/run-all` every 2 hours (`0 */2 * * *`) and polls `GET /admin/pipeline-status`. For streaming progress in an isolated subprocess, `POST /admin/run-all-stream` spawns `run_pipeline.py` over SSE.

---

## License

AGPL-3.0 (see [LICENSE](./LICENSE)).
