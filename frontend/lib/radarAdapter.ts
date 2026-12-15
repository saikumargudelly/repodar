import type { RadarRepo } from "@/lib/api";
import { normalizeVertical, type CanonicalVertical } from "@/lib/radarConstants";

export type RadarViewMode = "map" | "cards" | "table";
export type RadarHealthStatus = "Healthy" | "Caution" | "Critical";
export type MomentumTier = 1 | 2 | 3 | 4;

export function isEarlyGem(repo: RadarRepo): boolean {
  return repo.stars < 1000;
}

export function getNormalizedSustainabilityScore(repo: RadarRepo): number {
  const raw = repo.sustainability_score ?? 0;
  if (!Number.isFinite(raw) || raw <= 0) return 0;
  return raw <= 1 ? Math.round(raw * 100) : Math.round(raw);
}

export function getHealthStatus(repo: RadarRepo): RadarHealthStatus {
  const status = (repo.sustainability_status ?? "").trim().toUpperCase();
  if (status === "HEALTHY") return "Healthy";
  if (status === "CRITICAL" || status === "AT RISK") return "Critical";
  if (status === "CAUTION") return "Caution";

  const label = (repo.sustainability_label ?? "").trim().toUpperCase();
  if (label === "GREEN" || label === "HEALTHY" || label === "ANBU") {
    return "Healthy";
  }
  if (label === "RED" || label === "CRITICAL" || label === "LOW") {
    return "Critical";
  }
  if (
    label === "CAUTION" ||
    label === "YELLOW" ||
    label === "WARN" ||
    label === "WARNING"
  ) {
    return "Caution";
  }

  const score100 = getNormalizedSustainabilityScore(repo);
  if (score100 > 0 && score100 < 40) return "Critical";
  if (score100 > 0 && score100 < 60) return "Caution";
  return "Healthy";
}

export function getMomentumTier(
  vel: number,
  minVel: number,
  maxVel: number
): MomentumTier {
  if (!Number.isFinite(vel) || minVel >= maxVel) return 3;
  const minLog = Math.log1p(Math.max(0, minVel));
  const maxLog = Math.log1p(Math.max(0, maxVel));
  const span = Math.max(0.001, maxLog - minLog);
  const norm = Math.max(0, Math.min(1, (Math.log1p(Math.max(0, vel)) - minLog) / span));
  if (norm >= 0.75) return 4;
  if (norm >= 0.5) return 3;
  if (norm >= 0.25) return 2;
  return 1;
}

export function getTileTone(
  repo: RadarRepo,
  minVel = 0,
  maxVel = 0
): string {
  const tier = getMomentumTier(getDailyVelocity(repo), minVel, maxVel);
  if (getHealthStatus(repo) === "Critical") return `crit-t${tier}`;
  if (isEarlyGem(repo)) return `gem-t${tier}`;
  return `brk-t${tier}`;
}

export function getAccentColor(repo: RadarRepo): string {
  if (getHealthStatus(repo) === "Critical") return "#f85149";
  if (isEarlyGem(repo)) return "#a78bfa";
  return "#3fb950";
}

export function getDailyVelocity(repo: RadarRepo): number {
  const val = repo.vel ?? repo.star_velocity_7d ?? 0;
  return Number.isFinite(val) ? Math.max(0, Math.round(val)) : 0;
}

export function getRadarScore(repo: RadarRepo): number {
  if (typeof repo.breakout_score_normalized === "number" && Number.isFinite(repo.breakout_score_normalized)) {
    return Math.round(repo.breakout_score_normalized);
  }
  const raw = repo.breakout_score ?? repo.trend_score ?? 0;
  if (!Number.isFinite(raw) || raw <= 0) return 0;
  if (raw <= 1) return Math.round(raw * 100);
  if (raw <= 10) return Math.min(100, Math.round(raw * 20));
  return Math.min(100, Math.round(raw));
}

export function getGrowth7dPct(repo: RadarRepo): number {
  if (typeof repo.acceleration_ratio === "number" && Number.isFinite(repo.acceleration_ratio)) {
    return Math.round((repo.acceleration_ratio - 1) * 100);
  }
  if (typeof repo.acceleration === "number" && Number.isFinite(repo.acceleration)) {
    return Math.round(repo.acceleration);
  }
  return 0;
}

export function getCanonicalCategory(repo: RadarRepo): CanonicalVertical {
  return normalizeVertical(repo.category);
}

export function getTrendSeries(repo: RadarRepo): number[] {
  const fromDaily = (repo.daily_vel_series ?? []).filter(
    (v): v is number => typeof v === "number" && Number.isFinite(v)
  );
  if (fromDaily.length >= 2) return fromDaily.slice(-7);

  const fromSpark = (repo.sparkline ?? []).filter(
    (v): v is number => typeof v === "number" && Number.isFinite(v)
  );
  if (fromSpark.length >= 2) return fromSpark.slice(-7);

  const fromDeltas = (repo.daily_deltas ?? []).filter(
    (v): v is number => typeof v === "number" && Number.isFinite(v)
  );
  if (fromDeltas.length >= 2) return fromDeltas.slice(-7);

  const v = getDailyVelocity(repo);
  return [Math.max(0, Math.round(v * 0.7)), v];
}

export function formatStars(n: number): string {
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return `${n}`;
}

export function formatVelocity(v: number): string {
  if (v >= 1000) return `+${(v / 1000).toFixed(1)}k/d`;
  return `+${Math.round(v)}/d`;
}

export function formatAge(ageDays: number | null | undefined): string {
  if (ageDays == null || !Number.isFinite(ageDays)) return "—";
  if (ageDays >= 365) return `${(ageDays / 365).toFixed(1)}y`;
  return `${Math.round(ageDays)}d`;
}

export function buildWhySurfaced(repo: RadarRepo): string {
  const early = isEarlyGem(repo);
  const health = getHealthStatus(repo);
  const vel = getDailyVelocity(repo);
  const age = formatAge(repo.age_days);
  const sustScore = getNormalizedSustainabilityScore(repo);
  const sustLabel = (repo.sustainability_label || health).toUpperCase();

  const parts: string[] = [];

  if (early) {
    parts.push(`Early gem (<1k★) gaining ${formatVelocity(vel)}`);
  } else {
    parts.push(`Breakout signal averaging ${formatVelocity(vel)} over 7d`);
  }

  if (repo.age_days != null) {
    parts.push(`repo age ${age}`);
  }

  if (typeof repo.new_contributors_7d === "number" && repo.new_contributors_7d > 0) {
    parts.push(`${repo.new_contributors_7d} new contributors this week`);
  } else if (repo.latest_release_tag) {
    parts.push(`recent release ${repo.latest_release_tag}`);
  }

  if (health === "Caution") {
    parts.push(`flagged ${sustLabel} (${sustScore}/100 sustainability) — review maintainer concentration`);
  } else {
    parts.push(`sustainability ${sustLabel} (${sustScore}/100)`);
  }

  return `${parts.join(" · ")}.`;
}
