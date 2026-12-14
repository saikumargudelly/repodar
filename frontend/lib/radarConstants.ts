export const EARLY_VELOCITY_FLOOR = 20;
export const DEFAULT_VELOCITY_FLOOR = 50;
export const SPIKE_MEDIAN_MULTIPLIER = 4.0;
export const MIN_SUSTAINED_RISING_DAYS = 2;
export const MAX_SPIKE_RISING_DAYS = 2;
export const CHART_MAX_LINES = 8;

export const VERTICALS = [
  "AI / ML",
  "DevTools",
  "Web & Mobile",
  "Data & Infra",
  "Security",
  "OSS Tools",
] as const;

export type CanonicalVertical = (typeof VERTICALS)[number];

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
