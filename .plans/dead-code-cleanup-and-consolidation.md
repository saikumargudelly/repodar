# ExecPlan: Full-Stack Dead-Code Removal & Logic Consolidation

## Goal
Remove dead code from retired Repodar features (`/services`, `/research`, `/collections`, `/forecast`, `/onboarding`, legacy `/early-radar` UI), consolidate duplicated `/radar` math, constants, types, and query helpers across `frontend/` and `backend/`, and remove unused dependencies, CSS, and scratch files while keeping all active routes, `/radar` parity, and database schemas intact.

## Verified Context
### Backend
- `backend/app/main.py`: Registers `services_router`, `onboarding_router`, `research_router`, `forecast_router`, and `collections_router` (lines 636–649); schedules `_a2a_job` (`run_a2a_discovery_pipeline` from `app.services.a2a_ingestion`, lines 392–402); clears `"forecast"` namespace in `_run_pipeline_sync` (line 324).
- `backend/app/routers/__init__.py`: Re-exports `services_router`, `onboarding_router`, `research_router`, `forecast_router`, and `collections_router`.
- `backend/app/routers/profile.py`: Queries `UserOnboarding` directly (lines 53–55, 134–136), so `backend/app/models/user_onboarding.py` remains required.
- `backend/app/services/ecosystem.py`: Imports `ResearchScorer` from `app.services.research_intelligence` (line 16), so `research_intelligence.py` remains required even after removing `routers/research.py` and `services/research_agent.py`.
- `backend/app/services/scoring.py` & `backend/app/services/alert_engine.py`: `scoring.py` imports `compute_forecast` from `app.services.forecasting` (lines 982–989) when evaluating `breakout_probability` alert rules (`alert_engine.py` lines 100, 236).
- `backend/app/services/radar_constants.py`: Defines `EARLY_VELOCITY_FLOOR`, `DEFAULT_VELOCITY_FLOOR`, `SPIKE_MEDIAN_MULTIPLIER`, `MIN_SUSTAINED_RISING_DAYS`, `MAX_SPIKE_RISING_DAYS`, `CHART_MAX_LINES`, `VERTICALS` (6 canonical verticals), `VERTICAL_OVERRIDES`, `normalize_vertical`, `compute_trailing_3d_vel_series`, `ols_log_slope`, `evaluate_sustained_and_spike`, and `compute_winsorized_scores`.
- `backend/app/routers/dashboard.py`: Uses `radar_constants.py` in `get_breakout_radar`, while importing `VERTICAL_CATEGORY_MAP` from `app.routers.search` across `get_overview`, `get_breakout_radar`, `get_early_radar`, `get_category_metrics`, and `get_leaderboard`, and repeating `effective_stars_expr` (`case(...)`), `DailyMetric`, and `Repository` filter/subquery clauses (`_latest_daily_stars_subquery`, `_compute_velocity_consistency`, `_compute_velocity_consistency_preloaded`, `_compute_breakout`, `_map_to_early_category`).
- `backend/tests/`: `test_research_agent.py` tests `app.services.research_agent`; `test_research_intelligence.py` imports `_rank_repos_by_profile` from `app.services.research_agent` (line 4); `test_v1_remediated_regressions.py` imports `_breakout_probability` from `app.services.forecasting` (line 511).
- `backend/app/services/email_service.py`: References `.onrender.com` in `UNVERIFIED_FROM_SUFFIXES` (line 12) and warning text (line 51); `backend/app/services/a2a_ingestion.py` mentions Render/Fly cold-start (line 374).

### Frontend
- `frontend/lib/radarConstants.ts` & `frontend/lib/breakoutRaceMath.ts`: `lib/radarConstants.ts` holds the canonical 6 `VERTICALS` and Breakout Race math (`computeTrailing3dVelSeries`, `olsLogSlope`, `evaluateSustainedAndSpike`); `lib/breakoutRaceMath.ts` computes `computeBreakoutRaceLayout`, `buildMonotoneCubicPath`, and `resolveLabelCollisions` using those exports.
- `frontend/components/radar/radarConstants.ts`: Still defines a separate 9-vertical `RADAR_VERTICALS` (including `science` and `creative`), `STAGE_OPTIONS`, `SORT_OPTIONS`, `repoMatchesVertical`, `computeVerticalCounts`, `getLanguageDotColor`, `getSustainabilityColor`, and `getSignalStageBadge`.
- `frontend/lib/formatters.ts`: Exports `formatVerticalLabel`, `formatRepoAge`, `formatCompactStars`, `formatVelocity`, and `formatAsOfTimestamp`.
- `frontend/components/radar/BreakoutRace.tsx` & `frontend/app/api/og/radar/route.tsx`: Both import `computeBreakoutRaceLayout` from `@/lib/breakoutRaceMath` and formatters from `@/lib/formatters`; `og/radar/route.tsx` defines a local `STAGE_LABEL` map.
- `frontend/lib/api.ts`: Still contains dead endpoints and interfaces for `/forecast/*` (`ForecastResult`, `getForecast`, `getBulkForecasts`), `/collections/*` (`Collection`, `getTrendingCollections`, `createCollection`, `voteCollection`), `/onboarding/*` (`OnboardingStatus`, `getOnboardingStatus`, `saveOnboardingInterests`, `saveOnboardingWatchlist`, `saveOnboardingAlerts`, `completeOnboarding`, `skipOnboarding`, `resetOnboarding`), `/services/*` (`A2AService`, `A2ACapability`, `RegisterServiceResponse`, `getServices`, `getService`, `registerService`, `searchServices`), and `/research/*` (`api.research.*`, `Research*` interfaces, plus `"/research"` path check at line 57).
- Duplicate inline frontend interfaces: `WatchlistItem` in `frontend/app/overview/page.tsx` (line 104), `Repo` in `frontend/app/api/og/weekly/[weekId]/route.tsx` (line 9), and `UnifiedGridRow` in `frontend/app/landing/page.tsx` (if overlapping `api.ts`).
- `frontend/app/early-radar/page.tsx`: 330-line legacy table page calling `api.getEarlyRadar` (whereas `frontend/app/insights/page.tsx` and `frontend/app/onboarding/page.tsx` already redirect to `/radar`).
- Unused frontend files & deps: `frontend/components/DashboardSkeleton.tsx`, `frontend/components/filters/FilterPanel.tsx`, and `frontend/lib/localUser.ts` have zero imports; `lightweight-charts` in `frontend/package.json` has zero code imports (`frontend/README.md` only).
- `frontend/app/globals.css`: Contains legacy `.early-radar-filters-panel` (lines 2509–2541, 2976–2982) and `.onboarding-card` (line 2342) styles.
- Root / stray artifacts: `REPODAR_BRUTAL_AUDIT.md`, `FIX_SUMMARY.md`, `.DS_Store`, `frontend/.DS_Store`, `repodar.db-shm`.

## Constraints
- **Libraries & APIs:** Preserve all active routes (`/`, `/radar`, `/overview`, `/leaderboard`, `/network`, `/compare`, `/search`, `/explore`, `/topics`, `/orgs`, `/weekly`, `/repo/[owner]/[name]`, `/watchlist`, `/settings`, `/profile`, `/dev`, `/api/v1/*`, `/widget/*`, `/api/og/*`, `/subscribe/confirm`, `/feed.xml`) and their response contracts.
- **UI/Logic Parity:** Keep intact `BreakoutRace.tsx`, `/api/og/radar` Copy Card parity, canonical 6-vertical taxonomy, winsorized `0–100` scores, `zinc-400` sparklines, and the 56px icon-rail navigation on `/radar`.
- **Non-Goals:**
  - Do **not** delete SQLAlchemy models in `backend/app/models/` or Alembic migrations in `backend/alembic/`.
  - Do **not** delete Next.js App Router entrypoints (`page.tsx`, `layout.tsx`, `route.ts`, `middleware.ts`, `loading.tsx`, `error.tsx`, `not-found.tsx`).
  - Do **not** delete `backend/app/services/research_intelligence.py` (`ecosystem.py` depends on `ResearchScorer`).
  - Do **not** delete `README.md` or `OCI_DEPLOY_CHECKLIST.md`.

## Vertical Slices
- [x] **Slice 1: Remove killed backend routers, services & test references** — Scope: `backend/app/main.py`, `backend/app/routers/__init__.py`, `backend/app/routers/{services,research,collections,forecast,onboarding}.py`, `backend/app/services/{a2a_ingestion,research_agent,forecasting}.py`, `backend/app/services/{scoring,alert_engine}.py`, `backend/tests/{test_research_agent,test_research_intelligence,test_v1_remediated_regressions}.py` | Verify: `backend/.venv/bin/python -m compileall -q backend/app && cd backend && .venv/bin/pytest -q`
- [x] **Slice 2: Consolidate backend radar taxonomy, scoring & query helpers** — Scope: `backend/app/services/radar_constants.py`, `backend/app/services/scoring.py`, `backend/app/services/filter_engine.py`, `backend/app/services/email_service.py`, `backend/app/routers/search.py`, `backend/app/routers/dashboard.py` | Verify: `backend/.venv/bin/python -m compileall -q backend/app && cd backend && .venv/bin/pytest -q`
- [x] **Slice 3: Prune `frontend/lib/api.ts` & merge `/radar` math, constants, types & formatters** — Scope: `frontend/lib/{api,radarConstants,breakoutRaceMath,formatters}.ts`, `frontend/components/radar/{radarConstants.ts,BreakoutRace.tsx,RadarHeader.tsx,SignalDossierDrawer.tsx,SignalLedger.tsx}`, `frontend/app/radar/RadarClient.tsx`, `frontend/app/api/og/radar/route.tsx`, `frontend/app/api/og/weekly/[weekId]/route.tsx`, `frontend/app/overview/page.tsx` | Verify: `cd frontend && npx tsc --noEmit && npm run lint`
- [x] **Slice 4: Remove orphaned frontend components, convert `/early-radar`, prune CSS/deps & scratch files** — Scope: `frontend/components/{DashboardSkeleton.tsx,filters/FilterPanel.tsx}`, `frontend/lib/localUser.ts`, `frontend/app/early-radar/page.tsx`, `frontend/components/{Sidebar,AppShell}.tsx`, `frontend/app/globals.css`, `frontend/package.json`, `frontend/package-lock.json`, root/stray cleanup (`REPODAR_BRUTAL_AUDIT.md`, `FIX_SUMMARY.md`, `.DS_Store`, `frontend/.DS_Store`, `repodar.db-shm`) | Verify: `cd frontend && npm run lint && npm run build`

## Done-When Verification Commands
```sh
backend/.venv/bin/python -m compileall -q backend/app && cd backend && .venv/bin/pytest -q
cd frontend && npx tsc --noEmit && npm run lint && npm run build
```
