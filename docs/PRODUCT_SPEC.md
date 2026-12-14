# Repodar — Product Specification (PRD + FDD)

## 1. Problem Statement & Target Users

GitHub's native Trending page surfaces repositories **after** they have already accumulated significant star volume, making it a lagging indicator. Engineering teams, founders, and open-source researchers need early visibility into which repositories are accelerating right now, whether their growth is sustainable, and how they fit into the broader open-source ecosystem.

**Target Users:**
- **AI/ML & Software Engineers:** Discovering emerging frameworks, inference engines, developer tools, and libraries before mainstream adoption.
- **Technical Founders & VC / Ecosystem Analysts:** Tracking vertical momentum, breakout velocity, and organization-level open-source health.
- **Platform & DevRel Teams:** Monitoring repository watchlists, configuring spike/threshold alerts, and consuming programmatic metrics via Public API v1 or RSS feeds.

---

## 2. Core User Journeys

1. **Discover Breakout Repositories (`/radar`, `/early-radar`, `/overview`):**
   - Land on `/` (unauthenticated users see landing/overview; authenticated users are redirected to `/radar`).
   - Filter by vertical (`AI / ML`, `DevTools`, `Web & Mobile`, `Data & Infra`, `Security`, `OSS Tools`), velocity floors, or early-stage star caps.
2. **Evaluate Repository Health & Ecosystem (`/repo/[...id]`, `/compare`, `/orgs`, `/topics`, `/network`):**
   - Inspect historical stars, forks, contributors, PRs, releases, commit activity, social mentions, AI-generated summaries/explanations, and alternative/companion repositories.
   - Compare multiple repositories side-by-side (`/compare`).
3. **Search & Filter (`/search`, `/explore`):**
   - Query using natural language (LLM-parsed into structured GitHub/DB filters) or multi-facet filter presets (saveable per user).
4. **Track & Alert (`/watchlist`, `/alerts`, `/subscribe/confirm`):**
   - Add repositories to a personal watchlist with custom alert thresholds, email notifications, or SSRF-guarded webhook URLs.
   - Subscribe to daily, weekly, or monthly ecosystem digests.
5. **Consume Programmatically (`/dev`, `/docs`, `/api/v1/*`, `/feed.xml`):**
   - Generate API keys in `/dev`, query `/api/v1/repos` and `/api/v1/scores`, embed SVG widgets, or subscribe to vertical RSS feeds.

---

## 3. Functional Feature Inventory (Frontend ↔ Backend Mapping)

### Public Discovery & Analytics

| Feature | Frontend Route | Backend API Endpoint(s) | Auth |
| --- | --- | --- | --- |
| Landing & Redirect | `/`, `/landing` | `GET /health`, `POST /subscribe` | Public (Clerk redirects `/` → `/radar` when signed in) |
| Breakout Radar | `/radar` | `GET /dashboard/radar`, `GET /dashboard/languages` | Public |
| Early-Stage Radar | `/early-radar` | `GET /dashboard/early-radar` | Public |
| Ecosystem Overview | `/overview` | `GET /dashboard/overview`, `GET /dashboard/categories` | Public |
| Leaderboard | `/leaderboard` | `GET /dashboard/leaderboard` | Public |
| Explore & Saved Filters | `/explore` | `GET /filters/repos`, `POST /filters/repos`, `GET/POST/DELETE /filters/presets` | Read: Public; Presets: Clerk JWT |
| Natural-Language Search | `/search` | `GET /search`, `POST /search/parse` | Public |
| Repository Detail & Charts | `/repo/[...id]` | `GET /repos/{repo_id:path}`, `GET /repos/{repo_id:path}/metrics`, `GET /repos/{repo_id:path}/scores`, `GET /repos/{repo_id:path}/releases`, `GET /repos/{repo_id:path}/mentions`, `GET /repos/{repo_id:path}/commit-activity`, `GET /repos/{owner}/{name}/deep-summary`, `POST /repos/{owner}/{name}/delta-run`, `GET /ecosystem/{repo:path}`, `GET /alternatives/{repo:path}`, `GET /related-technologies/{repo:path}`, `POST /ecosystem/{repo:path}/report`, `GET /forks/repo/{owner}/{name}`, `GET /recommendations/similar/{owner}/{name}` | Public |
| Repository Comparison | `/compare` | `GET /repos/compare`, `GET /repos/compare/history` | Public |
| Topic Intelligence | `/topics` | `GET /topics/momentum`, `GET /topics/{topic}/repos` | Public |
| Organization Intelligence | `/orgs` | `GET /orgs/leaderboard` *(via `orgs.py`)* | Public |
| Contributor & Fork Network | `/network` | `GET /contributors/network`, `GET /contributors/repos-by-contributor/{login}`, `GET /contributors/top-repos`, `GET /forks/leaderboard` | Public |
| Weekly Digests & Reports | `/weekly`, `/weekly/[weekId]`, `/insights` | `GET /snapshots`, `GET /snapshots/{week_id}`, `GET /reports/weekly`, `GET /reports/monthly`, `GET /reports/history`, `GET /reports/history/{report_id}` | Public |
| OG Image & Snapshot Routes | `/api/og/radar`, `/api/og/leaderboard`, `/api/og/compare`, `/api/public-snapshot` | Next.js App Router API routes | Public |
| Static & Legal Pages | `/docs`, `/changelog`, `/privacy`, `/terms` | — | Public |

### Authenticated User & Developer Features

| Feature | Frontend Route | Backend API Endpoint(s) | Auth |
| --- | --- | --- | --- |
| Auth & Onboarding | `/sign-in`, `/sign-up`, `/sso-callback`, `/post-auth`, `/onboarding` | Clerk Hosted / SDK | Clerk |
| Watchlist Management | `/watchlist` | `GET /watchlist`, `POST /watchlist`, `PATCH /watchlist/{item_id}`, `DELETE /watchlist/{item_id}`, `GET /watchlist/check/{repo_id:path}`, `POST /watchlist/{item_id}/test-email` | Clerk JWT |
| Alerts & Webhook Rules | `/alerts` | `GET /dashboard/alerts`, `PATCH /dashboard/alerts/read-all`, `PATCH /dashboard/alerts/{alert_id}/read`, `GET /alerts/rules`, `POST /alerts/rules`, `DELETE /alerts/rules/{rule_id}` | Dashboard alerts: Public; Alert rules: Clerk JWT |
| Profile & Preferences | `/profile`, `/settings` | `GET /profile/preferences`, `PATCH /profile/preferences` | Clerk JWT |
| Personalized Recommendations | `/radar`, `/explore` | `GET /recommendations` | Clerk JWT |
| Developer API Keys | `/dev` | `POST /dev/keys`, `POST /dev/keys/ensure`, `GET /dev/keys`, `DELETE /dev/keys/{key_id}`, `GET /dev/keys/{key_id}/status` | Clerk JWT |
| Data Export | `/explore`, `/repo/[...id]` | `GET /export/repos`, `GET /export/metrics/{owner}/{name}` | Clerk JWT |
| Email Digest Subscription | `/landing`, `/subscribe/confirm` | `POST /subscribe`, `GET /subscribe/confirm`, `GET /unsubscribe` | Public (token-verified) |

### Programmatic & Syndication Endpoints (No Frontend Page)

| Surface | Endpoint(s) | Auth |
| --- | --- | --- |
| Public API v1 | `GET /api/v1/repos`, `GET /api/v1/repos/{repo_id:path}`, `GET /api/v1/scores`, `GET /api/v1/scores/{repo_id:path}` | `X-API-Key` header |
| RSS Feeds | `GET /feed.xml`, `GET /feed/{vertical}.xml` | Public |
| Embeddable Widgets | `GET /widget/...` (`widgets.py`) | Public |
| Admin & Pipeline Control | `POST /admin/run-all`, `POST /admin/run-all-sync`, `GET/POST /admin/run-all-stream`, `POST /admin/ingest`, `POST /admin/backfill`, `POST /admin/score`, `POST /admin/explain`, `POST /admin/discover`, `POST /admin/deduplicate`, `POST /admin/publish-weekly-snapshot`, `POST /admin/dispatch-digest`, `GET /admin/github-status`, `GET /admin/pipeline-status`, `GET /admin/status`, `GET /admin/db-pool-status`, `GET /admin/runtime-health`, `GET /admin/metrics`, `GET /admin/system-metrics`, `GET /admin/coverage-metrics`, `GET /dashboard/debug-db`, `GET /dashboard/logs` | `X-Admin-Key` (`ADMIN_SECRET_KEY` or `enterprise` API key) |

---

## 4. Scoring & Alerting Functional Behavior

### 4.1 `TrendScore` (0.0 – 1.0)
Computed daily in `backend/app/services/scoring.py` (`compute_trend_score`) from a 60-day `daily_metrics` window:
- **Weighted signals:**
  - `star_velocity_7d` (30%, normalized against 100 stars/day)
  - `acceleration` (20%, 7d velocity minus prior 7d velocity, normalized against 50)
  - `commit_frequency` (15%, 7d avg daily commit delta, normalized against 10 commits/day)
  - `contributor_growth_rate` (10%)
  - `pr_activity` (10%)
  - `fork_growth` (10%, 7d % fork increase, 5%/week = 1.0)
  - `release_boost` (3%, binary 1.0 if releases increased in last 7d)
  - `issue_spike` (2%)
- **Age damping:** `raw / ln(max(age_days, 2))`, clamped to `[0.0, 1.0]`, so early-stage repositories with strong velocity surface alongside mature projects.

### 4.2 `SustainabilityScore` (0.0 – 1.0)
Computed in `compute_sustainability_score`:
- **Formula:** `(contributor_growth_proxy * 0.3) + (issue_close_rate * 0.3) + (release_frequency * 0.2) + (fork_to_star_ratio_norm * 0.2)`
- **Labels:** `GREEN` (`>= 0.6`), `YELLOW` (`0.3 – 0.6`), `RED` (`< 0.3`).

### 4.3 Alerting & Anomaly Detection
- **Breakout / Spike Alerts (`trend_alerts`):** Generated when z-score exceeds `SPIKE_Z_THRESHOLD` (default `1.8`) with at least `SPIKE_MIN_HISTORY_DAYS` (default `7`) of history; `is_sustained` is flagged via `SPIKE_SUSTAINED_Z_THRESHOLD` (default `1.5`).
- **Custom Alert Rules (`alert_rules`):** Evaluated against `trend_score`, `sustainability_score`, `star_velocity_7d`, `acceleration`, `stars`, `daily_star_delta`, and `breakout_probability` using operators `>`, `>=`, `<`, `<=`, `==`.
- **Delivery:** Watchlist email notifications via Resend (`alert_notifications`), plus SSRF-guarded HTTP POST webhooks (blocking RFC 1918, loopback, link-local, and `fc00::/7` targets).

---

## 5. Non-Goals & Known Limitations

- **Research Workspace UI:** Backend models (`research_sessions`, `research_messages`, `research_pins`, `research_reports`, `research_shares`) exist in `backend/app/models/research.py`, but no `research` router is currently mounted in `backend/app/main.py` or exposed in the frontend.
- **A2A Service Registry UI:** `a2a_services` and `a2a_capabilities` models exist in `backend/app/models/a2a_service.py`, but no `services` router is currently mounted in `backend/app/main.py`.
- **SQLite Feature Parity:** Local SQLite development uses simplified `VIEW` stubs for `mv_language_radar`, `mv_topic_momentum`, `mv_leaderboard`, and `mv_org_health` instead of PostgreSQL `MATERIALIZED VIEW`s and `JSONB` GIN indexes.
- **Single-VM Pipeline Execution:** Heavy ingestion/scoring relies on `run_pipeline.py` (or `/admin/run-all` via GitHub Actions) rather than a distributed Celery worker cluster (the `Makefile` still contains legacy `celery` targets).
