import type { RadarRepo } from "./api";

export const EARLY_VELOCITY_FLOOR = 20;
export const DEFAULT_VELOCITY_FLOOR = 50;
export const SPIKE_MEDIAN_MULTIPLIER = 4.0;
export const MIN_SUSTAINED_RISING_DAYS = 2;
export const MAX_SPIKE_RISING_DAYS = 2;
export const CHART_MAX_LINES = 8;

export type RaceStage = "early" | "breakout" | "all";
export type RaceMode = "daily" | "cumulative";

export function computeTrailing3dVelSeries(deltas: (number | null)[]): (number | null)[] {
  return deltas.map((val, idx) => {
    if (val === null || !Number.isFinite(val)) return null;
    const window: number[] = [];
    for (let j = Math.max(0, idx - 2); j <= idx; j++) {
      const d = deltas[j];
      if (d !== null && Number.isFinite(d)) {
        window.push(d);
      }
    }
    if (window.length === 0) return null;
    return window.reduce((a, b) => a + b, 0) / window.length;
  });
}

export function olsLogSlope(values: number[]): number {
  const n = values.length;
  if (n < 2) return 0;
  let sumX = 0;
  let sumY = 0;
  const ys = values.map((v, idx) => {
    const y = Math.log(Math.max(v, 0) + 1);
    sumX += idx;
    sumY += y;
    return y;
  });
  const meanX = sumX / n;
  const meanY = sumY / n;
  let num = 0;
  let den = 0;
  for (let i = 0; i < n; i++) {
    const dx = i - meanX;
    num += dx * (ys[i] - meanY);
    den += dx * dx;
  }
  return den > 0 ? num / den : 0;
}

function median(nums: number[]): number {
  if (nums.length === 0) return 0;
  const sorted = [...nums].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 0 ? (sorted[mid - 1] + sorted[mid]) / 2 : sorted[mid];
}

export function evaluateSustainedAndSpike(
  deltas7d: (number | null)[],
  floor: number,
  velOverride?: number | null
): {
  eligible: boolean;
  sustained: boolean;
  isSpike: boolean;
  slope: number;
  risingDays: number;
} {
  const realVals = deltas7d.filter((v): v is number => v !== null && Number.isFinite(v));
  if (realVals.length < 7) {
    return { eligible: false, sustained: false, isSpike: false, slope: 0, risingDays: 0 };
  }
  const velSeries = computeTrailing3dVelSeries(deltas7d);
  const velVal =
    typeof velOverride === "number" && Number.isFinite(velOverride)
      ? velOverride
      : (velSeries[velSeries.length - 1] ?? 0);
  const eligible = velVal >= floor;
  let risingDays = 0;
  for (let i = 1; i < 7; i++) {
    if (realVals[i] > realVals[i - 1]) risingDays++;
  }
  const priorMedian = Math.max(median(realVals.slice(0, 6)), 1);
  const spikeJump = realVals[6] > SPIKE_MEDIAN_MULTIPLIER * priorMedian;
  const isSpike = spikeJump && risingDays < 3;
  const slope = olsLogSlope(realVals);
  const sustained =
    eligible && slope > 0 && risingDays >= MIN_SUSTAINED_RISING_DAYS && !isSpike;
  return { eligible, sustained, isSpike, slope, risingDays };
}

export interface RacePoint {
  x: number;
  y: number;
  value: number;
}

export interface RaceSeries {
  repo: RadarRepo;
  rank: number;
  deltas: number[];
  rawDeltas: (number | null)[];
  endpointValue: number;
  accelRatio: number;
  velocity7d: number;
  slope: number;
  points: RacePoint[];
  path: string;
  endX: number;
  endY: number;
  labelY: number;
}

export interface RaceTick {
  value: number;
  label: string;
  y: number;
}

export interface RaceLayout {
  series: RaceSeries[];
  yTicks: RaceTick[];
  trendingZoneY: number | null;
  logMin: number;
  logMax: number;
  eligibleCount: number;
  fullHistoryCount: number;
  maxAvailableDays: number;
}

/**
 * Fritsch–Carlson monotone cubic spline SVG path generator.
 * Guarantees zero overshoot between consecutive points.
 */
export function buildMonotoneCubicPath(points: { x: number; y: number }[]): string {
  const n = points.length;
  if (n === 0) return "";
  if (n === 1) return `M${points[0].x.toFixed(1)},${points[0].y.toFixed(1)}`;
  if (n === 2) {
    return `M${points[0].x.toFixed(1)},${points[0].y.toFixed(1)} L${points[1].x.toFixed(1)},${points[1].y.toFixed(1)}`;
  }

  const dx: number[] = new Array(n - 1);
  const dy: number[] = new Array(n - 1);
  const m: number[] = new Array(n - 1);

  for (let i = 0; i < n - 1; i++) {
    dx[i] = points[i + 1].x - points[i].x;
    dy[i] = points[i + 1].y - points[i].y;
    m[i] = dx[i] !== 0 ? dy[i] / dx[i] : 0;
  }

  const tangents: number[] = new Array(n);
  tangents[0] = m[0];
  tangents[n - 1] = m[n - 2];

  for (let i = 1; i < n - 1; i++) {
    if (m[i - 1] * m[i] <= 0) {
      tangents[i] = 0;
    } else {
      const common = dx[i - 1] + dx[i];
      tangents[i] = (3 * common) / ((common + dx[i]) / m[i - 1] + (common + dx[i - 1]) / m[i]);
    }
  }

  for (let i = 0; i < n - 1; i++) {
    if (m[i] === 0) {
      tangents[i] = 0;
      tangents[i + 1] = 0;
    } else {
      const a = tangents[i] / m[i];
      const b = tangents[i + 1] / m[i];
      const sq = a * a + b * b;
      if (sq > 9) {
        const tau = 3 / Math.sqrt(sq);
        tangents[i] = tau * a * m[i];
        tangents[i + 1] = tau * b * m[i];
      }
    }
  }

  let d = `M${points[0].x.toFixed(1)},${points[0].y.toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) {
    const h = dx[i] / 3;
    const cp1x = points[i].x + h;
    const cp1y = points[i].y + tangents[i] * h;
    const cp2x = points[i + 1].x - h;
    const cp2y = points[i + 1].y - tangents[i + 1] * h;
    d += ` C${cp1x.toFixed(1)},${cp1y.toFixed(1)} ${cp2x.toFixed(1)},${cp2y.toFixed(1)} ${points[i + 1].x.toFixed(1)},${points[i + 1].y.toFixed(1)}`;
  }
  return d;
}

function formatTickLabel(val: number): string {
  if (val >= 1000) {
    return `${(val / 1000).toFixed(val % 1000 === 0 ? 0 : 1)}k`;
  }
  return String(Math.round(val));
}

/**
 * Deterministic collision-avoidance pass guaranteeing >= minGap px vertical
 * spacing between right-edge labels within [topBound, bottomBound].
 */
export function resolveLabelCollisions(
  items: { idx: number; rawY: number }[],
  topBound: number,
  bottomBound: number,
  minGap = 14
): Map<number, number> {
  const sorted = [...items].sort((a, b) => a.rawY - b.rawY);
  const ys = sorted.map((it) => Math.max(topBound, Math.min(bottomBound, it.rawY)));

  // Forward pass: push overlapping labels down
  for (let i = 1; i < ys.length; i++) {
    if (ys[i] - ys[i - 1] < minGap) {
      ys[i] = ys[i - 1] + minGap;
    }
  }

  // Backward pass: if bottom overflowed, pull up
  if (ys.length > 0 && ys[ys.length - 1] > bottomBound) {
    ys[ys.length - 1] = bottomBound;
    for (let i = ys.length - 2; i >= 0; i--) {
      if (ys[i + 1] - ys[i] < minGap) {
        ys[i] = ys[i + 1] - minGap;
      }
    }
  }

  // Clamp top
  for (let i = 0; i < ys.length; i++) {
    ys[i] = Math.max(topBound, Math.min(bottomBound, ys[i]));
  }

  const out = new Map<number, number>();
  sorted.forEach((it, i) => out.set(it.idx, ys[i]));
  return out;
}

export function computeBreakoutRaceLayout(params: {
  repos: RadarRepo[];
  stage: RaceStage;
  mode?: RaceMode;
  width: number;
  height: number;
  margin: { top: number; right: number; bottom: number; left: number };
  maxLines?: number;
  minLabelGap?: number;
}): RaceLayout {
  const {
    repos,
    stage,
    mode = "daily",
    width,
    height,
    margin,
    maxLines = CHART_MAX_LINES,
    minLabelGap = 14,
  } = params;

  const velocityFloor = stage === "early" ? EARLY_VELOCITY_FLOOR : DEFAULT_VELOCITY_FLOOR;

  let maxAvailableDays = 0;
  let fullHistoryCount = 0;
  const evaluated = repos
    .map((repo) => {
      const rawDeltas: (number | null)[] = Array.isArray(repo.daily_deltas)
        ? repo.daily_deltas.slice(-7)
        : [];
      const realCount = rawDeltas.filter((v): v is number => v !== null && Number.isFinite(v)).length;
      if (realCount > maxAvailableDays) maxAvailableDays = realCount;
      if (realCount === 7) fullHistoryCount++;
      const status = evaluateSustainedAndSpike(rawDeltas, velocityFloor, repo.vel ?? repo.star_velocity_7d);
      return { repo, rawDeltas, status };
    })
    .filter((item) => item.status.eligible && item.status.sustained);

  const ranked = [...evaluated]
    .sort((a, b) => {
      if (b.status.slope !== a.status.slope) return b.status.slope - a.status.slope;
      return (b.repo.star_velocity_7d ?? 0) - (a.repo.star_velocity_7d ?? 0);
    })
    .slice(0, maxLines);

  const innerW = Math.max(120, width - margin.left - margin.right);
  const innerH = Math.max(60, height - margin.top - margin.bottom);

  if (ranked.length === 0) {
    return {
      series: [],
      yTicks: [],
      trendingZoneY: null,
      logMin: 0,
      logMax: 2,
      eligibleCount: 0,
      fullHistoryCount,
      maxAvailableDays,
    };
  }

  const getPlottedValues = (rawDeltas: (number | null)[]): (number | null)[] => {
    if (mode === "daily") {
      return computeTrailing3dVelSeries(rawDeltas);
    }
    let running = 0;
    return rawDeltas.map((v) => {
      if (v === null || !Number.isFinite(v)) return null;
      running += Math.max(v, 0);
      return running;
    });
  };

  const allValues = ranked.flatMap((item) =>
    getPlottedValues(item.rawDeltas)
      .filter((v): v is number => v !== null && Number.isFinite(v))
      .map((v) => Math.max(v, 1))
  );
  const maxVal = Math.max(...allValues, 10);
  const minVal = Math.min(...allValues, 1);

  // Choose 3 clean log10 ticks tailored to the active scale and mode.
  let tickValues: number[];
  if (mode === "cumulative") {
    if (maxVal < 400) {
      tickValues = [20, 100, 300];
    } else if (maxVal < 1500) {
      tickValues = [50, 250, 1000];
    } else if (maxVal < 8000) {
      tickValues = [100, 1000, 5000];
    } else {
      tickValues = [500, 2500, 10000];
    }
  } else if (stage === "early" && maxVal < 400) {
    tickValues = [10, 50, 200];
  } else if (maxVal < 1500) {
    tickValues = [10, 100, 1000];
  } else {
    tickValues = [100, 1000, 10000];
  }

  const logMin = Math.min(Math.log10(Math.max(minVal, 1)), Math.log10(tickValues[0]));
  const logMax = Math.max(Math.log10(maxVal * 1.15), Math.log10(tickValues[2]));
  const logSpan = Math.max(logMax - logMin, 0.5);

  const projectY = (val: number) => {
    const lv = Math.log10(Math.max(val, 1));
    const ratio = Math.max(0, Math.min(1, (lv - logMin) / logSpan));
    return margin.top + (1 - ratio) * innerH;
  };

  const yTicks: RaceTick[] = tickValues.map((value) => ({
    value,
    label: formatTickLabel(value),
    y: projectY(value),
  }));

  const rawSeries = ranked.map(({ repo, rawDeltas, status }, idx) => {
    const plotted = getPlottedValues(rawDeltas);
    const points: RacePoint[] = [];
    const deltas: number[] = [];
    plotted.forEach((v, dIdx) => {
      if (v === null || !Number.isFinite(v)) return;
      const clamped = Math.max(v, 1);
      deltas.push(clamped);
      points.push({
        x: margin.left + (dIdx / 6) * innerW,
        y: projectY(clamped),
        value: clamped,
      });
    });
    const path = buildMonotoneCubicPath(points);
    const lastPt = points[points.length - 1] ?? { x: margin.left + innerW, y: projectY(1), value: 1 };
    const endpointValue = lastPt.value;
    return {
      repo,
      rank: idx + 1,
      deltas,
      rawDeltas,
      endpointValue,
      accelRatio: repo.acceleration_ratio ?? 0,
      velocity7d: endpointValue,
      slope: status.slope,
      points,
      path,
      endX: lastPt.x,
      endY: lastPt.y,
    };
  });

  const labelYMap = resolveLabelCollisions(
    rawSeries.map((s, idx) => ({ idx, rawY: s.endY })),
    margin.top + 6,
    margin.top + innerH - 4,
    minLabelGap
  );

  const series: RaceSeries[] = rawSeries.map((s, idx) => ({
    ...s,
    labelY: labelYMap.get(idx) ?? s.endY,
  }));

  const trendingMedian =
    mode === "daily"
      ? ranked.find(
          (item) =>
            typeof item.repo.trending_median_velocity === "number" &&
            item.repo.trending_median_velocity > 0
        )?.repo.trending_median_velocity ?? null
      : null;
  const trendingZoneY = trendingMedian !== null ? projectY(trendingMedian) : null;

  return {
    series,
    yTicks,
    trendingZoneY,
    logMin,
    logMax,
    eligibleCount: evaluated.length,
    fullHistoryCount,
    maxAvailableDays,
  };
}
