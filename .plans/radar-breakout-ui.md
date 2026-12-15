# ExecPlan: `/radar` Breakout Radar UI/UX Overhaul

## Goal
Replace the `/radar` route with the high-density "Finviz meets Linear" Breakout Radar UI/UX, featuring a locked `100vh` 3-pane desktop shell (`50px` left rail | `1fr` main stage | `350px` right inspector), collapsible Hero Spotlight strip, `d3-hierarchy` squarified category-clustered Momentum Map, Cards grid, sortable Table view, responsive `< 1120px` Inspector drawer, and keyboard-first navigation wired to real `RadarRepo` data.

## Verified Context
- `frontend/app/radar/page.tsx`: `RadarPage` — server route rendering `RadarClient` and generating `/api/og/radar` metadata.
- `frontend/app/radar/RadarClient.tsx`: `RadarClient` — currently fetches `api.getRadar(...)` via `@tanstack/react-query`, manages `stage`, `vertical`, `searchQuery`, `sortBy`, and renders `RadarHeader`, `BreakoutRace`, `SignalLedger`, and `SignalDossierDrawer`.
- `frontend/components/radar/*`: `RadarHeader.tsx`, `BreakoutRace.tsx`, `SignalLedger.tsx`, `SignalDossierDrawer.tsx` — verified via repo-wide `grep` to be imported **only** by `frontend/app/radar/RadarClient.tsx` (`frontend/app/api/og/radar/route.tsx` only imports `computeBreakoutRaceLayout` and `RaceStage` from `frontend/lib/breakoutRaceMath.ts`). Can be replaced in place.
- `frontend/components/AppShell.tsx`: `AppShell` — already computes `isRadar = pathname === "/radar" || pathname.startsWith("/radar/")`, suppresses `<StatusBar />` on `/radar`, and sets `marginLeft` on `<main className="main-content">`.
- `frontend/components/Sidebar.tsx`: auto-collapses on `/radar` to a `56px` icon rail (line 159, 169, 948).
- `frontend/lib/api.ts`: `RadarRepo` (lines 393–428) provides `repo_id`, `owner`, `name`, `category`, `categories`, `github_url`, `description`, `trend_score`, `acceleration`, `star_velocity_7d`, `breakout_score`, `daily_vel_series`, `sparkline`, `momentum_stage`, `sustainability_label`, `sustainability_score`, `age_days`, `stars`, `primary_language`; also exposes `/watchlist` API methods.
- `frontend/lib/radarConstants.ts`: `RadarStage`, `RADAR_VERTICALS`, `normalizeVertical`, `repoMatchesVertical`, `computeVerticalCounts`, `getSignalStageBadge`.
- `frontend/app/layout.tsx`: already loads `Inter` and `JetBrains Mono` from Google Fonts.
- `frontend/package.json`: Next.js `^16.4.1`, React `19.2.3`, Tailwind CSS `^4.3.0`; `d3-hierarchy` and `@types/d3-hierarchy` are not yet installed.

## Constraints
- **Libraries & APIs:** Add only `d3-hierarchy` and `@types/d3-hierarchy` for pure squarified treemap math (`treemap`, `treemapSquarify`, `hierarchy`). Keep all sparklines and the 7-day pace area chart as lightweight inline SVGs (no Recharts or heavy charting libraries on `/radar`).
- **Real Data Only (No Fake Metrics):** Wire all primary metrics directly to `RadarRepo`. In the Inspector's Health Card, render the real `sustainability_score` bar + `sustainability_label`, and only render optional sub-bars if present on `RadarRepo`. Derive the `"Why it surfaced"` callout deterministically from real `RadarRepo` fields (stage, 7d velocity, age, sustainability label).
- **UX Upgrades Over Prototype:**
  1. Fix Early Gem + Caution collision: keep violet fill for Early Gems (`stars < 1000` / `early` stage) and add a dashed amber border (`rgba(251, 191, 36, 0.55)`) + amber warning dot when health is Caution.
  2. Use `d3-hierarchy` `treemapSquarify` recalculated via `ResizeObserver`, rendered with React DOM.
  3. Below `1120px`, render the Right Inspector as a slide-over drawer/bottom sheet with backdrop, closing on `Esc` or backdrop tap.
  4. Click-to-sort columns in Table View (Velocity, Stars, Score, Health) + keyboard shortcuts (`/` search, `j`/`k` step repos, `Esc` blur/close drawer).
- **Non-Goals:** Do not modify `/api/og/radar/route.tsx`, `frontend/lib/breakoutRaceMath.ts`, or `/early-radar`. Do not alter global styles for non-`/radar` routes.

## Vertical Slices
- [x] **Slice 1: Dependencies, Theme Tokens & Shell Adaptation** — Install `d3-hierarchy` + `@types/d3-hierarchy`, add scoped `/radar` CSS tokens (`--bg`, `--rail`, `--surface`, `--surface-2`, `--border`, `--border-hi`, `--emerald`, `--violet`, `--amber`, `--sky`, `--mono` tabular-nums) in `frontend/app/radar/radar.css` (imported by `RadarClient.tsx`), and adapt `AppShell.tsx` + `Sidebar.tsx` on `isRadar` for the `50px` slim rail and `100vh` locked desktop viewport (`overflow: hidden`, zero extra padding).
  - Scope: `frontend/package.json`, `frontend/app/radar/radar.css`, `frontend/components/AppShell.tsx`, `frontend/components/Sidebar.tsx`
  - Verify: `cd frontend && npm run lint && npx tsc --noEmit`
- [x] **Slice 2: Data Adapter, Top Bar, Collapsible Hero Strip & Category Filter Row** — Create `frontend/lib/radarAdapter.ts` (maps `RadarRepo` to normalized UI helpers: stage/health classification, deterministic `"Why it surfaced"` builder, 7-day trend series extraction, formatting), plus `RadarTopBar.tsx`, `HeroSpotlightStrip.tsx` (with collapse/compact toggle), and `RadarFilterRow.tsx`.
  - Scope: `frontend/lib/radarAdapter.ts`, `frontend/components/radar/RadarTopBar.tsx`, `frontend/components/radar/HeroSpotlightStrip.tsx`, `frontend/components/radar/RadarFilterRow.tsx`
  - Verify: `cd frontend && npx tsc --noEmit`
- [x] **Slice 3: Main Stage Views (Squarified Momentum Map, Cards Grid, Sortable Table)** — Build `MomentumMap.tsx` using `d3-hierarchy` (`treemap` + `treemapSquarify`) + `ResizeObserver` + React DOM tiles (with progressive disclosure `showLarge`/`showMed`/`showMini`, Early Gem + Caution dashed amber border & dot, and floating hover tooltip), `RadarCardsGrid.tsx` (`minmax(245px, 1fr)` + inline SVG sparklines), and `RadarTableView.tsx` (click-to-sort Velocity, Stars, Score, Health with sort indicators).
  - Scope: `frontend/components/radar/MomentumMap.tsx`, `frontend/components/radar/RadarCardsGrid.tsx`, `frontend/components/radar/RadarTableView.tsx`
  - Verify: `cd frontend && npx tsc --noEmit`
- [x] **Slice 4: Signal Inspector, Responsive `< 1120px` Drawer & `RadarClient` Integration** — Build `SignalInspector.tsx` (header + badge, description, smooth SVG gradient area chart, 2x2 metric grid, real `sustainability_score` health bar + optional sub-bars, deterministic `"Why it surfaced"` box, Watchlist + Open GitHub CTAs, and `< 1120px` slide-over drawer/sheet with backdrop & `Esc` close). Wire everything in `RadarClient.tsx` including URL param sync, `/` + `j`/`k` + `Esc` keyboard shortcuts, and remove unused legacy `components/radar/*` files (`RadarHeader.tsx`, `BreakoutRace.tsx`, `SignalLedger.tsx`, `SignalDossierDrawer.tsx`).
  - Scope: `frontend/components/radar/SignalInspector.tsx`, `frontend/app/radar/RadarClient.tsx`, cleanup of replaced `frontend/components/radar/*` files
  - Verify: `cd frontend && npm run lint && npm run build`

## Done-When Verification Commands
```sh
cd frontend && npm run lint && npx tsc --noEmit && npm run build
```
