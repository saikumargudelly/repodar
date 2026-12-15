"use client";

import React, { useId } from "react";
import type { RadarRepo } from "@/lib/api";
import {
  buildWhySurfaced,
  formatAge,
  formatStars,
  formatVelocity,
  getAccentColor,
  getDailyVelocity,
  getGrowth7dPct,
  getHealthStatus,
  getNormalizedSustainabilityScore,
  getRadarScore,
  getTrendSeries,
  isEarlyGem,
} from "@/lib/radarAdapter";

interface SignalInspectorProps {
  repo: RadarRepo | null;
  isLoading?: boolean;
  isWatchlisted: boolean;
  watchlistBusy?: boolean;
  onToggleWatchlist: (repo: RadarRepo) => void;
  isDrawerViewport: boolean;
  drawerOpen: boolean;
  onCloseDrawer: () => void;
}

function HealthBar({ label, value, color }: { label: string; value: number; color: string }) {
  const clamped = Math.max(0, Math.min(100, Math.round(value)));
  return (
    <div>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          fontSize: "11px",
          color: "var(--muted)",
          marginBottom: "4px",
        }}
      >
        <span>{label}</span>
        <span className="mono" style={{ color: "var(--text)" }}>
          {clamped}/100
        </span>
      </div>
      <div
        style={{
          height: "4px",
          background: "var(--bg)",
          borderRadius: "2px",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            height: "100%",
            borderRadius: "2px",
            width: `${clamped}%`,
            background: color,
          }}
        />
      </div>
    </div>
  );
}

export function SignalInspector({
  repo,
  isLoading,
  isWatchlisted,
  watchlistBusy,
  onToggleWatchlist,
  isDrawerViewport,
  drawerOpen,
  onCloseDrawer,
}: SignalInspectorProps) {
  const gradId = useId();

  const renderContent = () => {
    if (isLoading) {
      return (
        <div style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
          <div className="radar-skeleton" style={{ height: "42px" }} />
          <div className="radar-skeleton" style={{ height: "36px" }} />
          <div className="radar-skeleton" style={{ height: "148px" }} />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
            <div className="radar-skeleton" style={{ height: "54px" }} />
            <div className="radar-skeleton" style={{ height: "54px" }} />
            <div className="radar-skeleton" style={{ height: "54px" }} />
            <div className="radar-skeleton" style={{ height: "54px" }} />
          </div>
          <div className="radar-skeleton" style={{ height: "64px" }} />
          <div className="radar-skeleton" style={{ height: "72px" }} />
        </div>
      );
    }

    if (!repo) {
      return (
        <div
          style={{
            padding: "28px 16px",
            textAlign: "center",
            color: "var(--muted)",
            fontSize: "12.5px",
          }}
        >
          Select a repository from the stage to inspect its 7-day breakout signal.
        </div>
      );
    }

    const col = getAccentColor(repo);
    const early = isEarlyGem(repo);
    const health = getHealthStatus(repo);
    const isOk = health === "Healthy";
    const vel = getDailyVelocity(repo);
    const growth7d = getGrowth7dPct(repo);
    const score = getRadarScore(repo);
    const sustScore = getNormalizedSustainabilityScore(repo);
    const sustLabel = (repo.sustainability_label || health).toUpperCase();

    const trend = getTrendSeries(repo);
    const W = 290;
    const H = 96;
    const maxT = Math.max(...trend, 1);
    const minT = Math.min(...trend) * 0.8;
    const pts = trend.map((v, i) => [
      (i / Math.max(1, trend.length - 1)) * W,
      H - 8 - ((v - minT) / Math.max(1, maxT - minT)) * (H - 18),
    ]);
    const lineD = pts
      .map((p, i) => `${i === 0 ? "M" : "L"} ${p[0].toFixed(1)} ${p[1].toFixed(1)}`)
      .join(" ");
    const areaD = `${lineD} L ${W} ${H} L 0 ${H} Z`;
    const lastPt = pts[pts.length - 1] ?? [W, H / 2];

    const githubHref = repo.github_url || `https://github.com/${repo.owner}/${repo.name}`;

    // Optional extended sub-bars if present on RadarRepo
    const extra = repo as unknown as {
      commit_cadence_score?: number;
      bus_factor_score?: number;
      docs_hygiene_score?: number;
    };

    return (
      <>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "flex-start",
            gap: "8px",
          }}
        >
          <div style={{ minWidth: 0 }}>
            <div className="mono" style={{ fontSize: "11px", color: "var(--muted)" }}>
              {repo.owner} /
            </div>
            <div
              className="mono"
              style={{
                fontSize: "15px",
                fontWeight: 700,
                color: "#fff",
                wordBreak: "break-word",
              }}
            >
              {repo.name}
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: "6px", flexShrink: 0 }}>
            <span
              className="mono"
              style={{
                fontSize: "10px",
                fontWeight: 600,
                padding: "3px 7px",
                borderRadius: "4px",
                whiteSpace: "nowrap",
                border: `1px solid ${col}55`,
                color: col,
                background: `${col}15`,
              }}
            >
              {early ? "EARLY GEM" : "BREAKOUT"}
            </span>
            <button
              type="button"
              onClick={onCloseDrawer}
              aria-label="Close inspector"
              style={{
                background: "var(--surface-2)",
                border: "1px solid var(--border-hi)",
                color: "var(--text)",
                width: "26px",
                height: "26px",
                borderRadius: "6px",
                cursor: "pointer",
                fontSize: "12px",
                display: "grid",
                placeItems: "center",
              }}
            >
              ✕
            </button>
          </div>
        </div>

        <div style={{ fontSize: "12.5px", lineHeight: 1.48, color: "var(--muted)" }}>
          {repo.description || "Accelerating 7-day GitHub momentum signal."}
        </div>

        <div
          style={{
            background: "var(--surface)",
            border: "1px solid var(--border)",
            borderRadius: "9px",
            padding: "12px",
          }}
        >
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "baseline",
              marginBottom: "8px",
            }}
          >
            <div>
              <div className="mono" style={{ fontSize: "20px", fontWeight: 700, color: col }}>
                {formatVelocity(vel)}
              </div>
              <div style={{ fontSize: "11px", color: "var(--dim)" }}>
                7-day pace · {growth7d >= 0 ? `+${growth7d}%` : `${growth7d}%`} acceleration
              </div>
            </div>
            <span className="mono" style={{ fontSize: "11px", color: "var(--muted)" }}>
              {repo.primary_language || "Multi"}
            </span>
          </div>

          <svg
            viewBox={`0 0 ${W} ${H}`}
            style={{ width: "100%", height: "96px", display: "block", overflow: "visible" }}
            aria-label="7-day star velocity chart"
          >
            <defs>
              <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={col} stopOpacity="0.35" />
                <stop offset="100%" stopColor={col} stopOpacity="0.0" />
              </linearGradient>
            </defs>
            <path d={areaD} fill={`url(#${gradId})`} />
            <path d={lineD} fill="none" stroke={col} strokeWidth="2" />
            <circle
              cx={lastPt[0]}
              cy={lastPt[1]}
              r="3.5"
              fill="#fff"
              stroke={col}
              strokeWidth="2"
            />
          </svg>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "8px" }}>
          <div
            style={{
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: "8px",
              padding: "9px 10px",
            }}
          >
            <div style={{ fontSize: "10.5px", color: "var(--dim)", marginBottom: "3px" }}>
              Breakout Signal
            </div>
            <div className="mono" style={{ fontSize: "14px", fontWeight: 700 }}>
              {score} / 100
            </div>
          </div>
          <div
            style={{
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: "8px",
              padding: "9px 10px",
            }}
          >
            <div style={{ fontSize: "10.5px", color: "var(--dim)", marginBottom: "3px" }}>
              Total Stars
            </div>
            <div className="mono" style={{ fontSize: "14px", fontWeight: 700 }}>
              {formatStars(repo.stars)} ★
            </div>
          </div>
          <div
            style={{
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: "8px",
              padding: "9px 10px",
            }}
          >
            <div style={{ fontSize: "10.5px", color: "var(--dim)", marginBottom: "3px" }}>
              Repo Age
            </div>
            <div className="mono" style={{ fontSize: "14px", fontWeight: 700 }}>
              {formatAge(repo.age_days)}
            </div>
          </div>
          <div
            style={{
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: "8px",
              padding: "9px 10px",
            }}
          >
            <div style={{ fontSize: "10.5px", color: "var(--dim)", marginBottom: "3px" }}>
              Health Status
            </div>
            <div
              className="mono"
              style={{
                fontSize: "14px",
                fontWeight: 700,
                color: isOk ? "var(--emerald)" : "var(--amber)",
              }}
            >
              {health}
            </div>
          </div>
        </div>

        <div
          style={{
            background: "var(--surface)",
            border: "1px solid var(--border)",
            borderRadius: "9px",
            padding: "12px",
            display: "flex",
            flexDirection: "column",
            gap: "9px",
          }}
        >
          <HealthBar
            label={`Sustainability (${sustLabel})`}
            value={sustScore}
            color={isOk ? "var(--emerald)" : "var(--amber)"}
          />
          {typeof extra.commit_cadence_score === "number" && (
            <HealthBar
              label="Commit Cadence"
              value={extra.commit_cadence_score}
              color="var(--sky)"
            />
          )}
          {typeof extra.bus_factor_score === "number" && (
            <HealthBar
              label="Contributor Bus Factor"
              value={extra.bus_factor_score}
              color={extra.bus_factor_score >= 60 ? "var(--emerald)" : "var(--amber)"}
            />
          )}
          {typeof extra.docs_hygiene_score === "number" && (
            <HealthBar
              label="Docs & CI Hygiene"
              value={extra.docs_hygiene_score}
              color="var(--violet)"
            />
          )}
        </div>

        <div
          style={{
            fontSize: "12px",
            lineHeight: 1.45,
            padding: "10px 12px",
            borderRadius: "8px",
            border: `1px solid ${isOk ? "rgba(52,211,153,0.25)" : "rgba(251,191,36,0.25)"}`,
            background: isOk ? "rgba(52,211,153,0.07)" : "rgba(251,191,36,0.08)",
            color: isOk ? "#a7f3d0" : "#fde68a",
          }}
        >
          <b>Why it surfaced:</b> {buildWhySurfaced(repo)}
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr",
            gap: "8px",
            marginTop: "auto",
          }}
        >
          <button
            type="button"
            disabled={watchlistBusy}
            onClick={() => onToggleWatchlist(repo)}
            style={{
              background: "var(--surface-2)",
              border: `1px solid ${isWatchlisted ? "var(--sky)" : "var(--border-hi)"}`,
              color: isWatchlisted ? "var(--sky)" : "var(--text)",
              fontSize: "12px",
              fontWeight: 500,
              padding: "8px 10px",
              borderRadius: "7px",
              cursor: watchlistBusy ? "wait" : "pointer",
              textAlign: "center",
            }}
          >
            {isWatchlisted ? "★ Watchlisted" : "☆ Watchlist"}
          </button>
          <a
            href={githubHref}
            target="_blank"
            rel="noopener noreferrer"
            style={{
              background: "var(--text)",
              color: "#08090c",
              border: "1px solid var(--text)",
              fontSize: "12px",
              fontWeight: 600,
              padding: "8px 10px",
              borderRadius: "7px",
              textAlign: "center",
              textDecoration: "none",
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            Open GitHub ↗
          </a>
        </div>
      </>
    );
  };

  if (isDrawerViewport) {
    if (!drawerOpen) return null;
    return (
      <div
        style={{
          position: "fixed",
          inset: 0,
          zIndex: 70,
          display: "flex",
          justifyContent: "flex-end",
          background: "rgba(0, 0, 0, 0.65)",
          backdropFilter: "blur(3px)",
        }}
        onClick={onCloseDrawer}
      >
        <aside
          aria-label="Signal Inspector"
          onClick={(e) => e.stopPropagation()}
          style={{
            width: "min(380px, 100vw)",
            height: "100%",
            background: "var(--rail)",
            borderLeft: "1px solid var(--border)",
            padding: "18px 16px",
            display: "flex",
            flexDirection: "column",
            gap: "14px",
            overflowY: "auto",
          }}
        >
          {renderContent()}
        </aside>
      </div>
    );
  }

  if (!isDrawerViewport && !repo) {
    return null;
  }

  return (
    <aside
      aria-label="Signal Inspector"
      style={{
        background: "var(--rail)",
        borderLeft: "1px solid var(--border)",
        padding: "18px 16px",
        display: "flex",
        flexDirection: "column",
        gap: "14px",
        overflowY: "auto",
      }}
    >
      {renderContent()}
    </aside>
  );
}
