/**
 * Shared telemetry & label formatters across Repodar.
 */

const VERTICAL_LABEL_MAP: Record<string, string> = {
  all: "All",
  ai_ml: "AI / ML",
  agents_orchestration: "Agent Orchestration",
  agent_frameworks: "Agent Frameworks",
  oss_tools: "OSS Tools",
  data_pipeline: "Data Pipeline",
  data_infra: "Data & Infra",
  inference_serving: "Inference Serving",
  devtools: "DevTools",
  web_mobile: "Web & Mobile",
  llm_models: "LLM Models",
  model_training: "LLM Models",
  model_context_protocol: "Model Context Protocol",
  vector_database: "Vector Database",
  fine_tuning: "Fine-Tuning",
  rlhf_alignment: "RLHF & Alignment",
  deployment_infra: "Deployment Infra",
  multimodal: "Multimodal",
  evaluation: "Evaluation",
  security: "Security",
  blockchain: "Blockchain",
  science: "Science",
  creative: "Creative",
};

const ACRONYMS = new Set([
  "ai",
  "ml",
  "oss",
  "llm",
  "mcp",
  "api",
  "sdk",
  "cli",
  "pr",
  "db",
  "ui",
  "rlhf",
  "rag",
]);

/**
 * Convert raw category/vertical slugs (e.g. `agents_orchestration`, `oss_tools`)
 * into clean display labels. Preserves already-formatted labels.
 */
export function formatVerticalLabel(slug: string | null | undefined): string {
  if (!slug || !slug.trim()) return "Uncategorized";
  const raw = slug.trim();
  const key = raw.toLowerCase().replace(/[\s-]+/g, "_");
  if (VERTICAL_LABEL_MAP[key]) {
    return VERTICAL_LABEL_MAP[key];
  }
  // If already mixed-case / human readable without underscores, return as-is
  if (!raw.includes("_") && /[A-Z]/.test(raw)) {
    return raw;
  }
  return raw
    .split(/[_\s-]+/)
    .filter(Boolean)
    .map((word) => {
      const lower = word.toLowerCase();
      if (ACRONYMS.has(lower)) return lower.toUpperCase();
      return lower.charAt(0).toUpperCase() + lower.slice(1);
    })
    .join(" ");
}

/**
 * Format repository age in days (`null` -> `—`, `< 365` -> `157d`, `>= 365` -> `1.4y`).
 */
export function formatRepoAge(days: number | null | undefined): string {
  if (days === null || days === undefined || Number.isNaN(days) || days < 0) {
    return "—";
  }
  if (days < 365) {
    return `${Math.round(days)}d`;
  }
  return `${(days / 365).toFixed(1)}y`;
}

/**
 * Format star counts compactly (`6100` -> `6.1k`, `1500000` -> `1.5M`).
 */
export function formatCompactStars(n: number | null | undefined): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  const abs = Math.abs(n);
  if (abs >= 1_000_000) {
    return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  }
  if (abs >= 1_000) {
    return `${(n / 1_000).toFixed(1).replace(/\.0$/, "")}k`;
  }
  return String(Math.round(n));
}

/**
 * Format daily star velocity (`+438/d`, `+4.2/d`, `0/d`).
 */
export function formatVelocity(v: number | null | undefined): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  const rounded = Math.abs(v) >= 10 ? Math.round(v) : Number(v.toFixed(1));
  if (rounded === 0) return "0/d";
  const sign = rounded > 0 ? "+" : "-";
  const abs = Math.abs(rounded);
  const formatted = abs >= 1000 ? formatCompactStars(abs) : String(abs);
  return `${sign}${formatted}/d`;
}

/**
 * Format backend `as_of` ISO timestamp or YYYY-MM-DD date concisely.
 */
export function formatAsOfTimestamp(raw: string | null | undefined): string {
  if (!raw || !raw.trim()) return "—";
  const trimmed = raw.trim();
  // Pure date YYYY-MM-DD
  if (/^\d{4}-\d{2}-\d{2}$/.test(trimmed)) {
    return trimmed;
  }
  const dt = new Date(trimmed);
  if (Number.isNaN(dt.getTime())) return trimmed;
  const diffMs = Date.now() - dt.getTime();
  if (diffMs >= 0 && diffMs < 60 * 60 * 1000) {
    const mins = Math.max(1, Math.floor(diffMs / 60_000));
    return `${mins}m ago`;
  }
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const hh = String(dt.getUTCHours()).padStart(2, "0");
  const mm = String(dt.getUTCMinutes()).padStart(2, "0");
  return `${months[dt.getUTCMonth()]} ${dt.getUTCDate()}, ${dt.getUTCFullYear()} · ${hh}:${mm} UTC`;
}

/**
 * Format an ISO timestamp into relative age (`5m ago`, `2h ago`, `3d ago`) and staleness (>6h).
 */
export function formatRelativeTimestamp(raw: string | null | undefined): {
  label: string;
  isStale: boolean;
} {
  const updatedMs = raw ? Date.parse(raw) : NaN;
  const diffMs = Number.isFinite(updatedMs) ? Math.max(0, Date.now() - updatedMs) : NaN;
  if (!Number.isFinite(diffMs)) {
    return { label: "recently", isStale: false };
  }
  const label =
    diffMs < 60 * 60 * 1000
      ? `${Math.max(1, Math.floor(diffMs / 60_000))}m ago`
      : diffMs < 24 * 60 * 60 * 1000
        ? `${Math.floor(diffMs / 3_600_000)}h ago`
        : `${Math.floor(diffMs / 86_400_000)}d ago`;
  return { label, isStale: diffMs > 6 * 60 * 60 * 1000 };
}
