"""Canonical constants and pure math helpers for /radar."""

from __future__ import annotations

import math
from statistics import median
from typing import Iterable, Optional, Sequence

from sqlalchemy import String, or_

EARLY_VELOCITY_FLOOR = 20
DEFAULT_VELOCITY_FLOOR = 50
SPIKE_MEDIAN_MULTIPLIER = 4.0
MIN_SUSTAINED_RISING_DAYS = 2
MAX_SPIKE_RISING_DAYS = 2
CHART_MAX_LINES = 8

VERTICALS: tuple[str, ...] = (
    "AI / ML",
    "DevTools",
    "Web & Mobile",
    "Data & Infra",
    "Security",
    "OSS Tools",
)

# Shared vertical-slug -> DB category list used by /overview, /search, /leaderboard, /categories, and filters.
# /radar itself normalizes every output repo strictly into the 6 canonical VERTICALS above.
VERTICAL_CATEGORY_MAP: dict[str, list[str]] = {
    "ai_ml": [
        "AI / ML", "LLM Models", "LLM Model", "Agent Frameworks", "Agent Framework", "Inference Engines", "Inference Engine",
        "Fine-tuning Toolkits", "Fine-tuning", "Evaluation Frameworks", "Evaluation Framework", "Vector Databases", "Vector Database",
        "Model Serving / Runtimes", "Model Serving", "Distributed Compute / Infra", "Distributed Compute",
        "Model Context Protocol", "MCP Tools", "Agent-to-Agent", "Coding Assistant", "RAG Framework",
        "Speech & Audio", "Image Generation", "Video Generation",
        "Multimodal", "Reasoning", "AI Safety", "Prompt Engineering",
        "Synthetic Data",
    ],
    "devtools": ["DevTools"],
    "web_mobile": ["Web & Mobile", "Web Frameworks", "Web Framework", "Mobile"],
    "data_infra": [
        "Data & Infra", "Data & Infrastructure", "Data Engineering", "Data Pipeline",
        "Vector Databases", "Vector Database", "Database",
    ],
    "security": ["Security"],
    "oss_tools": ["OSS Tools"],
    "blockchain": ["Blockchain", "Fintech"],
    "science": ["Science & Research"],
    "creative": ["Creative & Gaming"],
}


def resolve_vertical_categories(vertical: Optional[str]) -> Optional[list[str]]:
    """Return DB category names for a non-'all' vertical slug, or None."""
    if not vertical or vertical.lower() == "all":
        return None
    return VERTICAL_CATEGORY_MAP.get(vertical)


def vertical_filter_clause(
    repo_model,
    vertical: Optional[str],
    include_categories_json: bool = False,
    dialect_name: Optional[str] = None,
):
    """Build SQLAlchemy filter expression for a vertical slug, or None if unfiltered."""
    cats = resolve_vertical_categories(vertical)
    if not cats:
        return None
    if not include_categories_json:
        return repo_model.category.in_(cats)
    if dialect_name == "postgresql":
        from sqlalchemy import cast, func
        from sqlalchemy.dialects.postgresql import JSONB, array

        return or_(
            repo_model.category.in_(cats),
            func.jsonb_exists_any(cast(repo_model.categories, JSONB), array(cats)),
        )
    return or_(
        repo_model.category.in_(cats),
        *[repo_model.categories.cast(String).ilike(f'%"{c}"%') for c in cats],
    )

VERTICAL_OVERRIDES: dict[str, str] = {
    "ducklelabs/duckle": "Data & Infra",
    "weifuwan/seatunnel-web": "Data & Infra",
    "ZhangJinHaHaHa/AgentLens": "AI / ML",
}


def normalize_vertical(
    full_name: Optional[str] = None,
    raw_category: Optional[str] = None,
    topics: Optional[Iterable[str]] = None,
    description: Optional[str] = None,
    language: Optional[str] = None,
) -> str:
    """Map any legacy category/topics/description into one of the 6 canonical VERTICALS."""
    if full_name and full_name in VERTICAL_OVERRIDES:
        return VERTICAL_OVERRIDES[full_name]

    cat = (raw_category or "").strip()
    if cat in VERTICALS:
        return cat

    text = " ".join(
        [
            cat.lower(),
            " ".join(t.lower() for t in (topics or [])),
            (description or "").lower(),
            (language or "").lower(),
        ]
    )

    if any(k in text for k in ("security", "vuln", "cve", "pentest", "exploit", "auth", "oauth", "crypto", "scanner")):
        return "Security"
    if any(
        k in text
        for k in (
            "ai",
            "ml",
            "llm",
            "agent",
            "rag",
            "inference",
            "transformer",
            "pytorch",
            "embedding",
            "langchain",
            "mcp",
            "diffusion",
            "model",
        )
    ):
        return "AI / ML"
    if any(
        k in text
        for k in (
            "data",
            "sql",
            "postgres",
            "duckdb",
            "clickhouse",
            "kafka",
            "etl",
            "pipeline",
            "warehouse",
            "lakehouse",
            "infra",
            "k8s",
            "kubernetes",
            "docker",
            "terraform",
            "observability",
            "telemetry",
            "prometheus",
            "seatunnel",
        )
    ):
        return "Data & Infra"
    if any(
        k in text
        for k in (
            "react",
            "next",
            "vue",
            "svelte",
            "flutter",
            "ios",
            "android",
            "swift",
            "kotlin",
            "mobile",
            "frontend",
            "css",
            "tailwind",
            "ui",
            "web",
        )
    ):
        return "Web & Mobile"
    if any(
        k in text
        for k in (
            "cli",
            "lsp",
            "compiler",
            "linter",
            "formatter",
            "debugger",
            "sdk",
            "ide",
            "editor",
            "devtool",
            "devtools",
            "testing",
            "build",
            "bundler",
        )
    ):
        return "DevTools"
    return "OSS Tools"


def compute_trailing_3d_vel_series(deltas: Sequence[Optional[int | float]]) -> list[Optional[float]]:
    """Compute trailing 3-day mean for each real point; preserve None for missing days."""
    out: list[Optional[float]] = []
    for i, val in enumerate(deltas):
        if val is None:
            out.append(None)
            continue
        window = [float(x) for x in deltas[max(0, i - 2) : i + 1] if x is not None]
        out.append(sum(window) / len(window) if window else None)
    return out


def ols_log_slope(values: Sequence[float]) -> float:
    """OLS linear regression slope on ln(max(v[i], 0) + 1) over indices 0..n-1."""
    n = len(values)
    if n < 2:
        return 0.0
    xs = list(range(n))
    ys = [math.log(max(v, 0.0) + 1.0) for v in values]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    num = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys))
    den = sum((x - mean_x) ** 2 for x in xs)
    return num / den if den > 0 else 0.0


def evaluate_sustained_and_spike(
    deltas_7d: Sequence[Optional[int | float]],
    floor: float,
    vel_override: Optional[float] = None,
) -> dict[str, object]:
    """Evaluate eligibility, sustained growth, OLS slope, and single-day spike status."""
    real_vals = [float(v) for v in deltas_7d if v is not None]
    if len(real_vals) < 7:
        return {
            "eligible": False,
            "sustained": False,
            "is_spike": False,
            "slope": 0.0,
            "rising_days": 0,
        }

    vel_series = compute_trailing_3d_vel_series(deltas_7d)
    vel_val = float(vel_override) if vel_override is not None else float(vel_series[-1] or 0.0)
    eligible = vel_val >= floor
    rising_days = sum(1 for i in range(1, 7) if real_vals[i] > real_vals[i - 1])
    prior_median = max(float(median(real_vals[:6])), 1.0)
    spike_jump = real_vals[6] > SPIKE_MEDIAN_MULTIPLIER * prior_median
    is_spike = spike_jump and rising_days < 3
    slope = ols_log_slope(real_vals)
    sustained = (
        eligible
        and slope > 0.0
        and rising_days >= MIN_SUSTAINED_RISING_DAYS
        and not is_spike
    )
    return {
        "eligible": eligible,
        "sustained": sustained,
        "is_spike": is_spike,
        "slope": slope,
        "rising_days": rising_days,
    }


def compute_winsorized_scores(raw_scores: Sequence[float]) -> list[int]:
    """Map raw scores to non-saturating 0-100 integers via P5/P95 piecewise scaling."""
    n = len(raw_scores)
    if n == 0:
        return []
    if n == 1:
        return [100]

    sorted_vals = sorted(raw_scores)

    def percentile(p: float) -> float:
        idx = p * (n - 1)
        lo = int(math.floor(idx))
        hi = int(math.ceil(idx))
        if lo == hi:
            return sorted_vals[lo]
        frac = idx - lo
        return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac

    p5 = percentile(0.05)
    p95 = percentile(0.95)
    max_v = sorted_vals[-1]

    raw_mapped: list[float] = []
    for v in raw_scores:
        if v <= p5:
            raw_mapped.append(0.0)
        elif v <= p95:
            span = max(p95 - p5, 1e-9)
            raw_mapped.append(((v - p5) / span) * 85.0)
        else:
            span = max(max_v - p95, 1e-9)
            raw_mapped.append(85.0 + ((v - p95) / span) * 15.0)

    # Ensure distinct raw scores in the top tail produce distinct integers.
    order = sorted(range(n), key=lambda i: raw_scores[i], reverse=True)
    ints = [int(round(max(0.0, min(100.0, val)))) for val in raw_mapped]
    for rank_idx in range(1, min(len(order), 10)):
        prev_i = order[rank_idx - 1]
        cur_i = order[rank_idx]
        if raw_scores[cur_i] < raw_scores[prev_i] and ints[cur_i] >= ints[prev_i]:
            ints[cur_i] = max(0, ints[prev_i] - 1)
    return ints
