"use client";

import React from "react";
import type { RadarRepo } from "@/lib/api";
import {
  formatStars,
  formatVelocity,
  getDailyVelocity,
  getGrowth7dPct,
  getRadarScore,
  getTrendSeries,
  isEarlyGem,
} from "@/lib/radarAdapter";

interface HeroSpotlightStripProps {
  repos: RadarRepo[];
  selectedId: string | null;
  onSelect: (repo: RadarRepo) => void;
  isLoading?: boolean;
}

export function HeroSpotlightStrip({
  repos,
  selectedId,
  onSelect,
  isLoading,
}: HeroSpotlightStripProps) {
  if (isLoading) {
    return (
      <section
        style={{
          flexShrink: 0,
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
          gap: "8px",
        }}
      >
        {[0, 1, 2].map((idx) => (
          <div key={idx} className="radar-skeleton" style={{ height: "44px" }} />
        ))}
      </section>
    );
  }

  if (repos.length === 0) return null;

  const sortedByVel = [...repos].sort((a, b) => getDailyVelocity(b) - getDailyVelocity(a));
  const topBrk = sortedByVel[0];
  const topGem = [...repos]
    .filter(isEarlyGem)
    .sort((a, b) => getRadarScore(b) - getRadarScore(a))[0];
  const topInf =
    [...repos]
      .filter((r) => r.repo_id !== topBrk.repo_id && r.repo_id !== topGem?.repo_id)
      .sort((a, b) => getGrowth7dPct(b) - getGrowth7dPct(a))[0] ??
    sortedByVel[1] ??
    topBrk;

  const picks = [
    { label: "TOP BREAKOUT", cls: "brk", col: "var(--emerald)", repo: topBrk },
    ...(topGem
      ? [{ label: "EARLY GEM", cls: "gem", col: "var(--violet)", repo: topGem }]
      : []),
    { label: "FASTEST INFLECTION", cls: "inf", col: "var(--sky)", repo: topInf },
  ];

  return (
    <section
      aria-label="Spotlight repositories"
      style={{
        flexShrink: 0,
        display: "grid",
        gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))",
        gap: "8px",
      }}
    >
      {picks.map((p) => {
        const r = p.repo;
        const trend = getTrendSeries(r);
        const maxT = Math.max(...trend, 1);
        const pts = trend
          .map((v, i) => `${(i / Math.max(1, trend.length - 1)) * 44},${16 - (v / maxT) * 13}`)
          .join(" ");

        return (
          <button
            key={p.label}
            type="button"
            title={r.description || `${r.owner}/${r.name}`}
            className={`radar-hero-card ${p.cls} ${r.repo_id === selectedId ? "selected" : ""}`}
            style={{
              padding: "8px 11px",
              borderRadius: "8px",
              flexDirection: "row",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "10px",
            }}
            onClick={() => onSelect(r)}
          >
            <div style={{ minWidth: 0, display: "flex", flexDirection: "column", gap: "2px" }}>
              <span
                className="mono"
                style={{
                  fontSize: "9.5px",
                  fontWeight: 600,
                  letterSpacing: "0.6px",
                  color: p.col,
                }}
              >
                {p.label} · {formatStars(r.stars)}★
              </span>
              <span
                className="mono"
                style={{
                  fontSize: "12.5px",
                  fontWeight: 700,
                  color: "#fff",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                <span style={{ color: "var(--muted)", fontWeight: 400 }}>{r.owner}/</span>
                {r.name}
              </span>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: "8px", flexShrink: 0 }}>
              <svg width="44" height="18" style={{ overflow: "visible" }} aria-hidden="true">
                <polyline fill="none" stroke={p.col} strokeWidth="1.6" points={pts} />
              </svg>
              <span className="mono" style={{ fontSize: "13px", fontWeight: 700, color: p.col }}>
                {formatVelocity(getDailyVelocity(r))}
              </span>
            </div>
          </button>
        );
      })}
    </section>
  );
}
