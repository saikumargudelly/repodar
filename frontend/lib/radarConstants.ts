import type { RadarRepo } from "@/lib/api";

export type RadarStage = "early" | "breakout" | "all";
export type RadarSortKey =
  | "breakout_score"
  | "trend_score"
  | "star_velocity_7d"
  | "acceleration"
  | "stars"
  | "age_days";

export const VERTICALS = [
  "AI / ML",
  "DevTools",
  "Web & Mobile",
  "Data & Infra",
  "Security",
  "OSS Tools",
] as const;

export type CanonicalVertical = (typeof VERTICALS)[number];

export const STAGE_OPTIONS: { key: RadarStage; label: string }[] = [
  { key: "early", label: "Early Gems (<1k)" },
  { key: "breakout", label: "Breakouts" },
  { key: "all", label: "All Signals" },
];

export const STAGE_LABEL: Record<RadarStage, string> = {
  early: "Early Gems (<1k)",
  breakout: "Breakouts",
  all: "All Signals",
};

export const SORT_OPTIONS: { key: RadarSortKey; label: string }[] = [
  { key: "breakout_score", label: "Breakout" },
  { key: "trend_score", label: "Trend Score" },
  { key: "star_velocity_7d", label: "7D Velocity" },
  { key: "acceleration", label: "Acceleration" },
  { key: "stars", label: "Stars" },
  { key: "age_days", label: "Age" },
];

export const RADAR_VERTICALS: { key: string; label: CanonicalVertical | "All"; categories: string[] }[] = [
  { key: "all", label: "All", categories: [] },
  {
    key: "ai_ml",
    label: "AI / ML",
    categories: [
      "AI / ML", "LLM Models", "LLM Model", "Agent Frameworks", "Agent Framework",
      "Inference Engines", "Inference Engine", "Fine-tuning Toolkits", "Fine-tuning",
      "Evaluation Frameworks", "Evaluation Framework", "Vector Databases", "Vector Database",
      "Model Serving / Runtimes", "Model Serving", "Distributed Compute / Infra", "Distributed Compute",
      "Model Context Protocol", "MCP Tools", "Agent-to-Agent", "Coding Assistant", "RAG Framework",
      "Speech & Audio", "Image Generation", "Video Generation", "Multimodal",
      "Reasoning", "AI Safety", "Prompt Engineering", "Synthetic Data",
    ],
  },
  { key: "devtools", label: "DevTools", categories: ["DevTools"] },
  {
    key: "web_mobile",
    label: "Web & Mobile",
    categories: ["Web & Mobile", "Web Frameworks", "Web Framework", "Mobile"],
  },
  {
    key: "data_infra",
    label: "Data & Infra",
    categories: [
      "Data & Infra", "Data & Infrastructure", "Data Engineering", "Data Pipeline",
      "Vector Databases", "Vector Database", "Database",
    ],
  },
  { key: "security", label: "Security", categories: ["Security"] },
  { key: "oss_tools", label: "OSS Tools", categories: ["OSS Tools"] },
];

const VERTICAL_CATEGORY_LOOKUP: Record<string, Set<string>> = Object.fromEntries(
  RADAR_VERTICALS.map((v) => [v.key, new Set(v.categories.map((c) => c.toLowerCase()))])
);

/** Map any raw category string or vertical slug into one of the 6 canonical VERTICALS. */
export function normalizeVertical(rawCategory: string | null | undefined): CanonicalVertical {
  const raw = (rawCategory ?? "").trim();
  if ((VERTICALS as readonly string[]).includes(raw)) {
    return raw as CanonicalVertical;
  }
  const lower = raw.toLowerCase();
  for (const v of RADAR_VERTICALS) {
    if (v.key === "all") continue;
    if (v.key === lower || v.label.toLowerCase() === lower || VERTICAL_CATEGORY_LOOKUP[v.key].has(lower)) {
      return v.label as CanonicalVertical;
    }
  }
  return "OSS Tools";
}

export function repoMatchesVertical(repo: RadarRepo, verticalKey: string): boolean {
  if (!verticalKey || verticalKey === "all") return true;
  const set = VERTICAL_CATEGORY_LOOKUP[verticalKey];
  if (!set) return true;
  const repoCats = [repo.category, ...(repo.categories ?? [])].filter(Boolean);
  return repoCats.some((c) => set.has(c.toLowerCase()));
}

export function computeVerticalCounts(repos: RadarRepo[]): Record<string, number> {
  const counts: Record<string, number> = { all: repos.length };
  for (const v of RADAR_VERTICALS) {
    if (v.key === "all") continue;
    counts[v.key] = repos.filter((r) => repoMatchesVertical(r, v.key)).length;
  }
  return counts;
}

const LANG_COLORS: Record<string, string> = {
  python: "#3572A5",
  typescript: "#3178c6",
  javascript: "#f1e05a",
  rust: "#dea584",
  go: "#00ADD8",
  golang: "#00ADD8",
  "c++": "#f34b7d",
  c: "#555555",
  swift: "#F05138",
  kotlin: "#A97BFF",
  java: "#b07219",
  zig: "#ec915c",
  shell: "#89e051",
  ruby: "#701516",
};

export function getLanguageDotColor(lang: string | null | undefined): string {
  if (!lang) return "var(--text-muted)";
  return LANG_COLORS[lang.trim().toLowerCase()] ?? "var(--text-muted)";
}

export function getSustainabilityColor(label: string | null | undefined): string {
  const key = (label ?? "").trim().toUpperCase();
  if (key === "GREEN" || key === "HEALTHY" || key === "ANBU") return "var(--accent-green)";
  if (key === "RED" || key === "CRITICAL" || key === "LOW") return "var(--accent-red)";
  return "var(--accent-yellow)";
}

export function getSignalStageBadge(repo: RadarRepo): "Early Gem" | "Breakout" | "Established" {
  if (repo.stars < 1000) return "Early Gem";
  if (
    repo.momentum_stage === "breakout" ||
    repo.momentum_stage === "pre_viral" ||
    repo.acceleration > 0 ||
    repo.star_velocity_7d >= 25
  ) {
    return "Breakout";
  }
  return "Established";
}
