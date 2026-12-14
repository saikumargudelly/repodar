"use client";

import React, { useState } from "react";
import Link from "next/link";
import type { RadarRepo } from "@/lib/api";
import { StatusDot } from "@/components/ui/StatusDot";
import { useToast } from "@/components/ToastProvider";
import {
  formatCompactStars,
  formatRepoAge,
  formatVelocity,
  formatVerticalLabel,
} from "@/lib/formatters";
import { getLanguageDotColor, getSignalStageBadge } from "@/lib/radarConstants";

const BACKEND_URL = (process.env.NEXT_PUBLIC_API_URL?.trim() || "http://localhost:8000").replace(/\/+$/, "");
const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL?.trim() || "https://repodar.vercel.app").replace(/\/+$/, "");

interface SignalDossierDrawerProps {
  repo: RadarRepo | null;
  currentIndex: number;
  totalCount: number;
  isCompared: boolean;
  compareDisabled: boolean;
  onClose: () => void;
  onStep: (delta: -1 | 1) => void;
  onToggleCompare: (repo: RadarRepo) => void;
}

function EnlargedTrajectoryChart({ sparkline, repoId }: { sparkline?: number[]; repoId: string }) {
  const pts = (sparkline ?? []).filter((n) => typeof n === "number" && !Number.isNaN(n));
  if (pts.length < 2) {
    return (
      <div
        style={{
          height: "110px",
          border: "1px solid var(--border)",
          borderRadius: "6px",
          background: "var(--bg-primary)",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontFamily: "var(--font-mono)",
          fontSize: "11px",
          color: "var(--text-muted)",
        }}
      >
        Insufficient daily snapshots for trajectory curve
      </div>
    );
  }

  const w = 368;
  const h = 112;
  const pad = { top: 14, right: 12, bottom: 20, left: 12 };
  const innerW = w - pad.left - pad.right;
  const innerH = h - pad.top - pad.bottom;

  const min = Math.min(...pts);
  const max = Math.max(...pts);
  const span = max - min || 1;
  const isUp = pts[pts.length - 1] >= pts[0];
  const color = isUp ? "var(--accent-green)" : "var(--accent-red)";
  const gradId = `dossier-grad-${repoId.replace(/[^a-zA-Z0-9_-]/g, "")}`;

  const coords = pts.map((val, i) => {
    const x = pad.left + (i / (pts.length - 1)) * innerW;
    const y = max === min ? pad.top + innerH / 2 : pad.top + (1 - (val - min) / span) * innerH;
    return [x, y] as const;
  });

  const linePath = coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L${coords[coords.length - 1][0].toFixed(1)},${pad.top + innerH} L${coords[0][0].toFixed(1)},${pad.top + innerH} Z`;
  const lastCoord = coords[coords.length - 1];
  const delta = pts[pts.length - 1] - pts[0];

  return (
    <div
      style={{
        border: "1px solid var(--border)",
        borderRadius: "6px",
        background: "var(--bg-primary)",
        padding: "10px 12px 6px",
      }}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: "4px",
          fontFamily: "var(--font-mono)",
          fontSize: "11px",
          fontVariantNumeric: "tabular-nums",
        }}
      >
        <span style={{ color: "var(--text-muted)" }}>{pts.length}-day star trajectory</span>
        <span style={{ color: delta >= 0 ? "var(--accent-green)" : "var(--accent-red)", fontWeight: 600 }}>
          {delta >= 0 ? "+" : ""}
          {delta.toLocaleString()} ★
        </span>
      </div>

      <svg width="100%" viewBox={`0 0 ${w} ${h}`} style={{ display: "block" }}>
        <defs>
          <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.14} />
            <stop offset="100%" stopColor={color} stopOpacity={0} />
          </linearGradient>
        </defs>
        <line x1={pad.left} y1={pad.top} x2={w - pad.right} y2={pad.top} stroke="var(--border)" strokeWidth="1" opacity={0.45} />
        <line x1={pad.left} y1={pad.top + innerH / 2} x2={w - pad.right} y2={pad.top + innerH / 2} stroke="var(--border)" strokeWidth="1" opacity={0.35} />
        <line x1={pad.left} y1={pad.top + innerH} x2={w - pad.right} y2={pad.top + innerH} stroke="var(--border)" strokeWidth="1" opacity={0.65} />

        <path d={areaPath} fill={`url(#${gradId})`} />
        <path d={linePath} fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx={lastCoord[0]} cy={lastCoord[1]} r="3.5" fill={color} stroke="var(--bg-primary)" strokeWidth="1.5" />

        <text
          x={pad.left}
          y={h - 4}
          fill="var(--text-muted)"
          fontSize="10"
          fontFamily="var(--font-mono)"
          style={{ fontVariantNumeric: "tabular-nums" }}
        >
          {formatCompactStars(pts[0])}
        </text>
        <text
          x={w - pad.right}
          y={h - 4}
          textAnchor="end"
          fill="var(--text-secondary)"
          fontSize="10"
          fontFamily="var(--font-mono)"
          style={{ fontVariantNumeric: "tabular-nums" }}
        >
          {formatCompactStars(pts[pts.length - 1])}
        </text>
      </svg>
    </div>
  );
}

function ScoreAnatomyBar({
  label,
  valueText,
  pct,
  color,
  hint,
}: {
  label: string;
  valueText: string;
  pct: number;
  color: string;
  hint: string;
}) {
  const clampedPct = Math.max(0, Math.min(100, pct));
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "4px" }}>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          fontSize: "12px",
        }}
      >
        <span style={{ color: "var(--text-secondary)", fontWeight: 500 }}>{label}</span>
        <span
          style={{
            fontFamily: "var(--font-mono)",
            fontSize: "12px",
            fontWeight: 600,
            color: "var(--text-primary)",
            fontVariantNumeric: "tabular-nums",
          }}
        >
          {valueText}
        </span>
      </div>
      <div
        style={{
          height: "4px",
          borderRadius: "2px",
          background: "var(--bg-primary)",
          border: "1px solid var(--border)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            width: `${clampedPct}%`,
            height: "100%",
            background: color,
            transition: "width 0.2s ease",
          }}
        />
      </div>
      <span style={{ fontSize: "11px", color: "var(--text-muted)", lineHeight: 1.35 }}>{hint}</span>
    </div>
  );
}

export function SignalDossierDrawer({
  repo,
  currentIndex,
  totalCount,
  isCompared,
  compareDisabled,
  onClose,
  onStep,
  onToggleCompare,
}: SignalDossierDrawerProps) {
  const { showToast } = useToast();
  const [copiedBadge, setCopiedBadge] = useState(false);

  if (!repo) return null;

  const breakoutVal = repo.breakout_score ?? repo.trend_score ?? 0;
  const trendVal = repo.trend_score ?? 0;
  const accelVal = repo.acceleration ?? 0;
  const sustainVal = repo.sustainability_score ?? 0;
  const stageBadge = getSignalStageBadge(repo);
  const badgeSvgUrl = `${BACKEND_URL}/widget/badge/${repo.owner}/${repo.name}.svg`;
  const badgeMarkdown = `[![Repodar Trend](${badgeSvgUrl})](${SITE_URL}/repo/${repo.owner}/${repo.name})`;

  const handleCopyBadge = async () => {
    try {
      await navigator.clipboard.writeText(badgeMarkdown);
      setCopiedBadge(true);
      showToast("README badge Markdown copied!", "success");
      setTimeout(() => setCopiedBadge(false), 2000);
    } catch {
      showToast("Could not copy badge Markdown.", "error");
    }
  };

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 80,
        display: "flex",
        justifyContent: "flex-end",
      }}
    >
      {/* Subtle Backdrop Dim */}
      <div
        onClick={onClose}
        aria-hidden="true"
        style={{
          position: "absolute",
          inset: 0,
          background: "rgba(0, 0, 0, 0.45)",
        }}
      />

      {/* 420px Right-Aligned Obsidian Slide-Over (Bottom Sheet on <768px) */}
      <aside
        role="dialog"
        aria-label={`Signal dossier for ${repo.owner}/${repo.name}`}
        className="radar-dossier-sheet"
        style={{
          position: "relative",
          width: "min(420px, 100vw)",
          height: "100%",
          background: "var(--bg-surface)",
          borderLeft: "1px solid var(--border)",
          display: "flex",
          flexDirection: "column",
          zIndex: 81,
        }}
      >
        <style>{`
          @media (max-width: 767px) {
            .radar-dossier-sheet {
              position: fixed !important;
              left: 0 !important;
              right: 0 !important;
              bottom: 0 !important;
              top: auto !important;
              width: 100% !important;
              height: auto !important;
              max-height: 82vh !important;
              border-left: none !important;
              border-top: 1px solid var(--border) !important;
              border-top-left-radius: 16px !important;
              border-top-right-radius: 16px !important;
            }
          }
        `}</style>
        {/* Top Utility Strip */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "12px 18px",
            borderBottom: "1px solid var(--border)",
            flexShrink: 0,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <span
              style={{
                fontFamily: "var(--font-mono)",
                fontSize: "11px",
                color: "var(--text-muted)",
                fontVariantNumeric: "tabular-nums",
              }}
            >
              SIGNAL {currentIndex >= 0 ? String(currentIndex + 1).padStart(2, "0") : "—"} /{" "}
              {String(totalCount).padStart(2, "0")}
            </span>
            <div style={{ display: "inline-flex", gap: "4px" }}>
              <button
                type="button"
                aria-label="Previous signal (k)"
                onClick={() => onStep(-1)}
                disabled={currentIndex <= 0}
                style={{
                  width: "24px",
                  height: "24px",
                  borderRadius: "4px",
                  border: "1px solid var(--border)",
                  background: "var(--bg-primary)",
                  color: currentIndex <= 0 ? "var(--text-muted)" : "var(--text-secondary)",
                  fontFamily: "var(--font-mono)",
                  fontSize: "11px",
                  cursor: currentIndex <= 0 ? "not-allowed" : "pointer",
                  opacity: currentIndex <= 0 ? 0.45 : 1,
                }}
              >
                ↑
              </button>
              <button
                type="button"
                aria-label="Next signal (j)"
                onClick={() => onStep(1)}
                disabled={currentIndex >= totalCount - 1}
                style={{
                  width: "24px",
                  height: "24px",
                  borderRadius: "4px",
                  border: "1px solid var(--border)",
                  background: "var(--bg-primary)",
                  color: currentIndex >= totalCount - 1 ? "var(--text-muted)" : "var(--text-secondary)",
                  fontFamily: "var(--font-mono)",
                  fontSize: "11px",
                  cursor: currentIndex >= totalCount - 1 ? "not-allowed" : "pointer",
                  opacity: currentIndex >= totalCount - 1 ? 0.45 : 1,
                }}
              >
                ↓
              </button>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close dossier (Esc)"
            style={{
              height: "26px",
              padding: "0 8px",
              borderRadius: "4px",
              border: "1px solid var(--border)",
              background: "transparent",
              color: "var(--text-muted)",
              fontFamily: "var(--font-mono)",
              fontSize: "11px",
              cursor: "pointer",
            }}
          >
            Esc
          </button>
        </div>

        {/* Scrollable Body */}
        <div
          style={{
            flex: 1,
            overflowY: "auto",
            padding: "18px",
            display: "flex",
            flexDirection: "column",
            gap: "18px",
          }}
        >
          {/* Repo Header */}
          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "10px" }}>
              <h2
                style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: "16px",
                  fontWeight: 700,
                  color: "var(--text-primary)",
                  wordBreak: "break-word",
                  lineHeight: 1.3,
                  margin: 0,
                }}
              >
                <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>{repo.owner}/</span>
                {repo.name}
              </h2>
              <a
                href={repo.github_url}
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  height: "26px",
                  padding: "0 9px",
                  borderRadius: "5px",
                  border: "1px solid var(--border)",
                  background: "var(--bg-primary)",
                  color: "var(--text-secondary)",
                  fontFamily: "var(--font-sans)",
                  fontSize: "11px",
                  fontWeight: 500,
                  textDecoration: "none",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "4px",
                  flexShrink: 0,
                }}
              >
                GitHub ↗
              </a>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
              <span
                style={{
                  fontSize: "11px",
                  color: "var(--text-secondary)",
                  background: "var(--bg-primary)",
                  border: "1px solid var(--border)",
                  borderRadius: "4px",
                  padding: "2px 8px",
                }}
              >
                {formatVerticalLabel(repo.category)}
              </span>

              <span
                style={{
                  fontFamily: "var(--font-mono)",
                  fontSize: "10px",
                  color:
                    stageBadge === "Early Gem"
                      ? "var(--accent-green)"
                      : stageBadge === "Breakout"
                        ? "var(--accent-yellow)"
                        : "var(--text-muted)",
                  border: "1px solid var(--border)",
                  borderRadius: "4px",
                  padding: "2px 7px",
                }}
              >
                {stageBadge}
              </span>

              {repo.primary_language && (
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: "5px",
                    fontSize: "11px",
                    color: "var(--text-secondary)",
                  }}
                >
                  <span
                    style={{
                      width: "6px",
                      height: "6px",
                      borderRadius: "50%",
                      background: getLanguageDotColor(repo.primary_language),
                    }}
                  />
                  {repo.primary_language}
                </span>
              )}

              <StatusDot label={repo.sustainability_label} size="sm" />
            </div>
          </div>

          {/* Full Untruncated Description */}
          <p
            style={{
              margin: 0,
              fontSize: "13px",
              color: "var(--text-secondary)",
              lineHeight: 1.55,
            }}
          >
            {repo.description?.trim() || "No repository description recorded yet."}
          </p>

          {/* Enlarged Trajectory Chart */}
          <EnlargedTrajectoryChart sparkline={repo.sparkline} repoId={repo.repo_id} />

          {/* 2x2 Metric Grid */}
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "1fr 1fr",
              gap: "8px",
            }}
          >
            <div
              style={{
                padding: "10px 12px",
                borderRadius: "6px",
                border: "1px solid var(--border)",
                background: "var(--bg-primary)",
              }}
            >
              <div style={{ fontSize: "10px", color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                Stars
              </div>
              <div
                style={{
                  marginTop: "4px",
                  fontFamily: "var(--font-mono)",
                  fontSize: "16px",
                  fontWeight: 600,
                  color: "var(--text-primary)",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {formatCompactStars(repo.stars)}
              </div>
            </div>

            <div
              style={{
                padding: "10px 12px",
                borderRadius: "6px",
                border: "1px solid var(--border)",
                background: "var(--bg-primary)",
              }}
            >
              <div style={{ fontSize: "10px", color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                7D Velocity
              </div>
              <div
                style={{
                  marginTop: "4px",
                  fontFamily: "var(--font-mono)",
                  fontSize: "16px",
                  fontWeight: 600,
                  color: repo.star_velocity_7d > 0 ? "var(--accent-green)" : "var(--text-primary)",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {formatVelocity(repo.star_velocity_7d)}
              </div>
            </div>

            <div
              style={{
                padding: "10px 12px",
                borderRadius: "6px",
                border: "1px solid var(--border)",
                background: "var(--bg-primary)",
              }}
            >
              <div style={{ fontSize: "10px", color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                Acceleration
              </div>
              <div
                style={{
                  marginTop: "4px",
                  fontFamily: "var(--font-mono)",
                  fontSize: "16px",
                  fontWeight: 600,
                  color: accelVal > 0 ? "var(--accent-green)" : accelVal < 0 ? "var(--accent-red)" : "var(--text-primary)",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {accelVal > 0 ? "+" : ""}
                {accelVal.toFixed(2)}
              </div>
            </div>

            <div
              style={{
                padding: "10px 12px",
                borderRadius: "6px",
                border: "1px solid var(--border)",
                background: "var(--bg-primary)",
              }}
            >
              <div style={{ fontSize: "10px", color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.05em" }}>
                Repo Age
              </div>
              <div
                style={{
                  marginTop: "4px",
                  fontFamily: "var(--font-mono)",
                  fontSize: "16px",
                  fontWeight: 600,
                  color: "var(--text-primary)",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {formatRepoAge(repo.age_days)}
              </div>
            </div>
          </div>

          {/* Score Anatomy */}
          <div
            style={{
              border: "1px solid var(--border)",
              borderRadius: "6px",
              padding: "12px 14px",
              display: "flex",
              flexDirection: "column",
              gap: "12px",
              background: "var(--bg-primary)",
            }}
          >
            <div
              style={{
                fontFamily: "var(--font-mono)",
                fontSize: "10px",
                color: "var(--text-muted)",
                textTransform: "uppercase",
                letterSpacing: "0.06em",
              }}
            >
              Score Anatomy
            </div>

            <ScoreAnatomyBar
              label="Breakout Score"
              valueText={breakoutVal.toFixed(2)}
              pct={Math.min(100, (breakoutVal / 4.5) * 100)}
              color="var(--accent-green)"
              hint="Composite momentum blending acceleration, velocity inflection, novelty, and consistency."
            />
            <ScoreAnatomyBar
              label="Trend Score"
              valueText={trendVal.toFixed(3)}
              pct={Math.min(100, trendVal * 100)}
              color="var(--text-primary)"
              hint="Age-damped 0–1 demand index combining star velocity, commits, PRs, and forks."
            />
            <ScoreAnatomyBar
              label="Acceleration (7D vs Prior)"
              valueText={`${accelVal > 0 ? "+" : ""}${accelVal.toFixed(2)}/d`}
              pct={Math.min(100, (Math.max(0, accelVal) / 100) * 100)}
              color={accelVal >= 0 ? "var(--accent-green)" : "var(--accent-red)"}
              hint="Change in daily star velocity over the last 7 days compared to the prior 7-day window."
            />
            <ScoreAnatomyBar
              label="Sustainability"
              valueText={`${Math.round(sustainVal * 100)}%`}
              pct={Math.min(100, sustainVal * 100)}
              color={
                sustainVal >= 0.6
                  ? "var(--accent-green)"
                  : sustainVal >= 0.3
                    ? "var(--accent-yellow)"
                    : "var(--accent-red)"
              }
              hint="Maintenance resilience from contributor growth, issue close rate, release cadence, and fork ratio."
            />
          </div>

          {repo.topics && repo.topics.length > 0 && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: "6px" }}>
              {repo.topics.slice(0, 8).map((t) => (
                <span
                  key={t}
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: "10.5px",
                    color: "var(--text-muted)",
                    background: "var(--bg-primary)",
                    border: "1px solid var(--border)",
                    borderRadius: "4px",
                    padding: "2px 7px",
                  }}
                >
                  {t}
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Sticky Footer CTAs */}
        <div
          style={{
            padding: "14px 18px",
            borderTop: "1px solid var(--border)",
            background: "var(--bg-surface)",
            display: "flex",
            flexDirection: "column",
            gap: "8px",
            flexShrink: 0,
          }}
        >
          <Link
            href={`/repo/${repo.owner}/${repo.name}`}
            style={{
              height: "36px",
              borderRadius: "6px",
              background: "var(--text-primary)",
              color: "var(--bg-primary)",
              fontFamily: "var(--font-sans)",
              fontSize: "13px",
              fontWeight: 600,
              textDecoration: "none",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            Open Full Deep Dive →
          </Link>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
            <button
              type="button"
              onClick={() => void handleCopyBadge()}
              style={{
                height: "32px",
                borderRadius: "6px",
                border: "1px solid var(--border)",
                background: "var(--bg-primary)",
                color: "var(--text-secondary)",
                fontFamily: "var(--font-sans)",
                fontSize: "12px",
                fontWeight: 500,
                cursor: "pointer",
              }}
            >
              {copiedBadge ? "✓ Copied Badge" : "Copy README Badge"}
            </button>

            <button
              type="button"
              disabled={compareDisabled}
              onClick={() => onToggleCompare(repo)}
              style={{
                height: "32px",
                borderRadius: "6px",
                border: `1px solid ${isCompared ? "var(--text-primary)" : "var(--border)"}`,
                background: isCompared ? "var(--bg-elevated)" : "var(--bg-primary)",
                color: isCompared ? "var(--text-primary)" : "var(--text-secondary)",
                fontFamily: "var(--font-sans)",
                fontSize: "12px",
                fontWeight: 500,
                cursor: compareDisabled ? "not-allowed" : "pointer",
                opacity: compareDisabled ? 0.45 : 1,
              }}
            >
              {isCompared ? "✓ In Compare" : "Add to Compare"}
            </button>
          </div>
        </div>
      </aside>
    </div>
  );
}
