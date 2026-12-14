# Repodar Production Rescue Summary

## Verification Results

All backend and frontend verification checks ran after the final edit and exited with code `0`:

- **Backend syntax check:** `backend/.venv/bin/python -m compileall -q backend/app` — passed (exit code `0`)
- **Backend test suite:** `cd backend && .venv/bin/pytest -q` — **204 passed**, 0 failed
- **Frontend TypeScript check:** `cd frontend && npx tsc --noEmit` — passed (exit code `0`, 0 errors)
- **Frontend production build:** `cd frontend && npm run build` (`next build` 16.5.1 Turbopack) — passed (exit code `0`, 31/31 static pages generated)

---

## Changes by Phase

### Phase 1: Backend Security, Quota Protection & Broken Endpoints
- **Modified** `backend/app/auth.py`
  - Removed the unverified JWT `iss` fallback that dynamically fetched JWKS from `{iss}/.well-known/jwks.json`.
  - Enforced strict RS256 signature verification solely against the configured `CLERK_JWKS_URL`.
- **Modified** `backend/app/routers/dashboard.py`
  - Protected `GET /dashboard/debug-db` and `GET /dashboard/logs` with `Depends(require_admin_key)` (`X-Admin-Key` / `ADMIN_SECRET_KEY`).
- **Modified** `backend/app/routers/repositories.py`
  - Added per-IP `slowapi` rate limiting (`5/hour`) on `POST /repos/{owner}/{name}/delta-run` returning HTTP `429` when exceeded.
- **Modified** `backend/app/services/github_client.py`
  - Updated `fetch_repo_metrics` to detect GitHub HTTP `403`/`429` and GraphQL `RATE_LIMITED` errors, read and log `X-RateLimit-Reset`, `X-RateLimit-Remaining`, and `Retry-After`, and halt the batch cleanly without falling back to per-repo REST calls.
- **Modified** `backend/app/routers/subscribe.py`
  - Converted `_dispatch_confirmation` to `async def` and dispatched it via FastAPI `BackgroundTasks` so `await send_email(...)` executes and logs delivery failures.
- **Modified** `backend/app/routers/public_api.py`
  - Replaced invalid `Repository.stars` / `Repository.repo_id` / `ComputedMetric.momentum_score` lookups with `Repository.stars_snapshot`, case-insensitive `owner`/`name` resolution, and batch/joined `ComputedMetric` + `DailyMetric` queries keyed on `Repository.id` UUID, returning live `trend_score` and `sustainability_score`.

### Phase 2: Public Discovery, Scope-Creep Removal & Navigation
- **Modified** `frontend/middleware.ts`
  - Added `/overview(.*)`, `/radar(.*)`, `/early-radar(.*)`, `/orgs(.*)`, and `/subscribe/confirm(.*)` to `isPublicRoute`.
  - Gated personal/authenticated routes (`/watchlist`, `/settings`, `/profile`, `/post-auth`, `/alerts`, `/dev`) behind Clerk protection; removed `/onboarding(.*)` from `isPublicRoute`.
- **Modified** `frontend/components/AppShell.tsx`
  - Synced `PUBLIC_PREFIXES` and `NO_SHELL_PREFIXES` with the public discovery routes and `/subscribe` confirmation route.
- **Modified** `frontend/app/post-auth/page.tsx`, `frontend/app/sign-in/[[...sign-in]]/page.tsx`, `frontend/app/sign-up/[[...sign-up]]/page.tsx`
  - Bypassed the 4-step onboarding redirect; newly signed-in users are routed directly to a validated `redirect_url` query param or `/radar` by default.
- **Modified** `frontend/app/onboarding/page.tsx`, `frontend/app/profile/page.tsx`
  - Replaced `/onboarding` with an automatic redirect to `/radar` and removed the onboarding reset section from `/profile`.
- **Modified** `frontend/lib/api.ts`
  - Added a `10,000ms` `AbortController` timeout per attempt in `apiFetch` with clean retryable timeout error messages for backend cold starts.
- **Modified** `frontend/app/radar/page.tsx`, `frontend/app/overview/page.tsx`, `frontend/app/early-radar/page.tsx`
  - Added/updated clean retryable error states when backend telemetry requests time out or fail.
- **Modified** `frontend/components/Sidebar.tsx`, `frontend/components/ui/CommandPalette.tsx`, `frontend/app/robots.ts`
  - Removed the hardcoded `"Saikumar"` fallback in `Sidebar.tsx` (unauthenticated visitors see a clean `Sign In` CTA).
  - Updated primary sidebar navigation to: **Breakout Radar** (`/radar`), **Overview** (`/overview`), **Leaderboard** (`/leaderboard`), **Compare** (`/compare`), **Search** (`/search`), **Weekly** (`/weekly`), and **Watchlist** (`/watchlist`).
  - Removed all navigation links and references to `/services`, `/research`, `/collections`, and `/onboarding`.
- **Modified** `frontend/components/StatusBar.tsx`, `frontend/components/charts/ModernCategoryTrendScore.tsx`, `frontend/app/orgs/page.tsx`, `frontend/app/globals.css`
  - Removed Naruto-themed SVGs, elemental badges, `NinjaRankPill` CSS, and `chakra-*`/`sharingan-*`/`narutorun-*` styles.
- **Modified** `frontend/app/repo/[...id]/page.tsx`
  - Removed the 90-day linear `ForecastChart` projection widget from the repository detail view.
- **Deleted**
  - `frontend/components/NinjaRankPill.tsx`
  - `frontend/components/repo/ForecastCard.tsx`
  - `frontend/components/forecast/ForecastChart.tsx`
  - `frontend/app/services/page.tsx`, `frontend/app/services/[id]/page.tsx`
  - `frontend/app/research/page.tsx`, `frontend/app/research/[id]/page.tsx`, `frontend/app/research/share/[token]/page.tsx`
  - `frontend/app/collections/page.tsx`, `frontend/components/collections/CollectionsList.tsx`

### Phase 3: Landing Page Rewrite, Distribution Loops & Subscribe Route
- **Modified** `frontend/app/landing/page.tsx`
  - Updated hero copy to: *"GitHub Trending shows what already peaked. Repodar shows what's about to."* with concise positioning around star acceleration, sub-1,000-star breakouts, and maintenance health (free, no login required).
  - Removed all hardcoded fake numbers (`12,840`, `4,200`, `32.8%`, `+2.1% MOM`, `Agent Frameworks +42.5% MOM`, fabricated stream entries) and the `$12 → $0` pricing block; wired live API data (`overview`, `weeklyReport`, `getAlerts`, `leaderboard`, `early-radar`) with skeletons and retry buttons, plus a working weekly digest signup form (`POST /subscribe`).
  - Updated top nav primary CTA to **Open Live Radar** (`/radar`) with **Sign In** secondary, and fixed the footer `App Dashboard` link to point to `/radar`.
- **Modified** `frontend/components/repo/RepoHeader.tsx`
  - Added **Copy README Badge** popover previewing `<BACKEND_URL>/widget/badge/<owner>/<name>.svg` and providing 1-click Markdown copy (`[![Repodar Trend](...)](...)`).
  - Added **Share** dropdown (1-click Copy URL + Share on X).
- **Added / Modified** `frontend/app/compare/CompareClient.tsx`, `frontend/app/compare/page.tsx`
  - Removed unnecessary sign-in gate when adding repos on `/compare`.
  - Added header **Share / Copy URL** and **Share on X** controls alongside the bottom share bar.
  - Added server-side `generateMetadata()` in `frontend/app/compare/page.tsx` explicitly setting `openGraph.images` and `twitter.images` to `/api/og/compare`. (Verified `frontend/app/repo/[...id]/layout.tsx` already sets `openGraph.images` and `twitter.images` to `/api/og/repo/${owner}/${name}`.)
- **Added** `frontend/app/subscribe/confirm/page.tsx` (and `api.confirmSubscription` in `frontend/lib/api.ts`)
  - Reads `?token=...`, calls `GET /subscribe/confirm?token=...` once, and renders Loading / Subscription Confirmed / Invalid Confirmation Link states with an **Open Live Radar** CTA (`/radar`).

---

## Environment Variables to Verify Before Pushing to `main`

### Backend (Render)
| Variable | Purpose | Notes |
|---|---|---|
| `CLERK_JWKS_URL` | Clerk RS256 JWKS endpoint | **Mandatory** — no issuer fallback remains; auth returns `503` if unset |
| `ADMIN_SECRET_KEY` | `X-Admin-Key` secret for `/admin/*`, `/dashboard/debug-db`, `/dashboard/logs` | Note: code reads `ADMIN_SECRET_KEY` (not `ADMIN_KEY`) |
| `FRONTEND_URL` | Base URL for confirmation/unsubscribe/alert links in emails and RSS | e.g. `https://repodar.vercel.app` (no trailing slash needed) |
| `RESEND_API_KEY` | Resend API key for digest & confirmation emails | Emails skip silently with a warning log if unset |
| `RESEND_FROM_EMAIL` | Sender email address on verified Resend domain | Defaults to `alerts@repodar.vercel.app` |
| `GITHUB_TOKEN` | GitHub PAT for ingestion & `/repos/{owner}/{name}/delta-run` | Verify quota & validity before running pipeline |

### Frontend (Vercel)
| Variable | Purpose | Notes |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | Backend API base URL used by `apiFetch`, README badges, RSS, and OG routes | e.g. `https://<render-service>.onrender.com` |
| `NEXT_PUBLIC_SITE_URL` | Public frontend origin used in README badge links, `metadataBase`, sitemap, and OG image URLs | e.g. `https://repodar.vercel.app` |
