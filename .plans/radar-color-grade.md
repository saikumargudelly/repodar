# ExecPlan: `/radar` Velocity-Graded Color System

## Goal
Replace the flat 3-color tile fills on `/radar` with a 4-tier velocity-graded Emerald/Violet/Crimson momentum palette and demote `Caution` (`YELLOW`) from a full-tile brown fill to a crisp amber indicator dot, restoring Finviz-style visual hierarchy across `MomentumMap`, `RadarCardsGrid`, `RadarTableView`, and `RadarFilterRow`.

## Verified Context
- `frontend/lib/radarAdapter.ts`: `getHealthStatus`, `getTileTone`, `getAccentColor`, `getDailyVelocity`
- `frontend/app/radar/radar.css`: `.radar-tm-inner.*` tile gradient classes scoped under `.radar-page`
- `frontend/components/radar/MomentumMap.tsx`: renders `.radar-tm-inner` tiles and tooltip
- `frontend/components/radar/RadarCardsGrid.tsx`: renders card grid badges and velocity colors
- `frontend/components/radar/RadarFilterRow.tsx`: renders the 3-item color legend

## Constraints
- **Pure Frontend:** No backend changes; derive tiers from `RadarRepo` in `radarAdapter.ts`.
- **Scoped CSS:** Keep all new `.radar-tm-inner` tier classes inside `frontend/app/radar/radar.css` under `.radar-page` using `globals.css` base surfaces (`#262524`, `#1e1d1c`).
- **No Slop:** No continuous inline `rgba()` string concatenation; use 4 discrete CSS tier classes.

## Vertical Slices
- [x] **Slice 1: Color-Grade Math & CSS Tiers** — Add `getMomentumTier(repo, maxVel)` (1–4 via log-scaled velocity) and `isCriticalRisk(repo)` in `radarAdapter.ts`; update `getTileTone` / `getAccentColor` so `Caution` keeps Emerald/Violet hue and `Critical` (`RED`) uses Coral-Red; define `.tier-1`..`.tier-4` gradients in `radar.css`.
  - Scope: `frontend/lib/radarAdapter.ts`, `frontend/app/radar/radar.css`
  - Verify: `cd frontend && npx eslint lib/radarAdapter.ts && npx tsc --noEmit`
- [x] **Slice 2: Apply Across Map, Cards & Legend** — Pass `maxVel` / tier classes into `MomentumMap.tsx`, refine `RadarCardsGrid.tsx` badges (show `EARLY GEM` / `BREAKOUT` + subtle `Caution` amber dot instead of shouting `CAUTION` on 72% of cards), and update `RadarFilterRow.tsx` legend to explain `Breakout (Emerald)`, `Early Gem (Violet)`, `Intensity = Velocity`, and `Amber Dot = Caution`.
  - Scope: `frontend/components/radar/MomentumMap.tsx`, `frontend/components/radar/RadarCardsGrid.tsx`, `frontend/components/radar/RadarFilterRow.tsx`
  - Verify: `cd frontend && npx eslint components/radar/ lib/radarAdapter.ts && npx tsc --noEmit`

## Done-When Verification Commands
```sh
cd frontend && npx eslint app/radar/RadarClient.tsx lib/radarAdapter.ts components/radar/ && npx tsc --noEmit
```
