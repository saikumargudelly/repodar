# ADR: Breakout Radar Velocity-Graded Color System

## Context
Live `/dashboard/radar` data (`n = 147` signals) shows:
- `YELLOW` (`Caution`): 106 repos (72%)
- `GREEN` (`Healthy`): 37 repos (25%)
- `RED` (`Critical`): 4 repos (3%)
- `vel` range: `29/d` to `14,613.7/d` (median `378/d`)

Because the current UI in [radarAdapter.ts](file:///Users/saikumargudelly/Projects/repodar/frontend/lib/radarAdapter.ts) and [radar.css](file:///Users/saikumargudelly/Projects/repodar/frontend/app/radar/radar.css) maps `Caution` directly to an amber/brown tile fill (`caution-brk`), 72% of the treemap in `stage=breakout` / `stage=all` renders as flat muddy brown, while `stage=early` renders as a uniform wall of identical dark purple.

## Decision
Separate **Momentum Intensity + Stage (Tile Fill)** from **Maintainer Health (Indicator Dot & Badge)**:
1. **Hue = Stage / Risk:**
   - **Breakouts (`>= 1k★`)**: Emerald (`#3fb950` / `#34d399`)
   - **Early Gems (`< 1k★`)**: Violet (`#a78bfa`)
   - **Critical Risk (`RED` / `Critical`, ~3%)**: Coral-Red (`#f85149`)
2. **Fill Intensity (4-Tier Percentile/Log Grade) = Velocity:**
   - Compute a normalized momentum intensity `0..1` per view using log-scaled velocity (`log1p(vel) / log1p(maxVel)`), bucketed into 4 clean visual tiers (`tier-4` brightest → `tier-1` deepest).
   - High-velocity leaders glow with higher saturation and border contrast; lower-velocity repos recede into subtle tinted charcoal (`var(--bg-surface)`), eliminating visual flatness.
3. **Health Signal (`Caution` / `Critical`) = Micro-Indicator, Not Brown Fill:**
   - `Caution` (`YELLOW`) keeps its Emerald or Violet momentum fill and displays a crisp `6px` amber dot (`#d29922`) in the tile/card header and `Caution` text in the Table/Inspector.
   - `Critical` (`RED`) uses a subtle crimson tint + red dot so true anomalies stand out.

## 7-Axis System Design Evaluation
1. **System Boundaries:** Pure presentation logic in `radarAdapter.ts` (`getMomentumTier`, `getHealthStatus`) + CSS classes in `radar.css`. Zero backend API changes required.
2. **Data & State Ownership:** Derived deterministically from `RadarRepo` (`vel`, `star_velocity_7d`, `stars`, `sustainability_label`, `sustainability_status`, `sustainability_score`) inside `useMemo` per filtered view.
3. **Concurrency & Race Conditions:** Stateless pure functions; no async state or race conditions.
4. **Failure Modes & Resilience:** Handles `maxVel === 0`, missing `sustainability_label`, and single-repo filters gracefully (defaults to `tier-3` or `Healthy` without `NaN` or division by zero).
5. **Resource Budgets:** `O(N)` pass over `<= 150` repos (< 0.1ms); zero extra bundle bytes or DOM nodes beyond the 6px dot.
6. **Security & Trust Boundaries:** Read-only client-side styling derived from already-sanitized `RadarRepo` fields; no HTML injection.
7. **Trade-Offs & Rejected Alternatives:**
   - *Rejected 1: Keep 3 flat fills (Emerald / Violet / Amber) and tune opacity.* Rejected because 72% of real repos are `YELLOW`, so any amber fill still turns ~3/4 of the treemap brown/yellow and hides velocity differences within `stage=early`.
   - *Rejected 2: Continuous inline `rgba()` styles per tile.* Rejected in favor of 4 discrete CSS gradient tiers (`.tier-1`..`.tier-4`) in `radar.css` so hover/selected states, borders, and theme tokens remain predictable and maintainable.
   - *Assumptions that would invalidate this:* If backend `sustainability_label` distribution shifts to >50% `RED`, `Critical` crimson fills would dominate and should also be demoted to a dot/border.

## Open Decisions
- Whether `Card` and `Table` views should also use the 4-tier accent intensity or keep clean `var(--bg-surface)` cards with colored velocity numbers + health dots.
