"use client";

import React from "react";
import type { RadarRepo } from "@/lib/api";
import {
  formatStars,
  formatVelocity,
  getAccentColor,
  getCanonicalCategory,
  getDailyVelocity,
  getHealthStatus,
  getRadarScore,
  getTrendSeries,
  isEarlyGem,
} from "@/lib/radarAdapter";

interface RadarCardsGridProps {
  repos: RadarRepo[];
  selectedId: string | null;
  onSelect: (repo: RadarRepo) => void;
}

export function RadarCardsGrid({
  repos,
  selectedId,
  onSelect,
}: RadarCardsGridProps) {
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(245px, 1fr))",
        gap: "10px",
        overflowY: "auto",
        paddingBottom: "10px",
      }}
    >
      {repos.map((r) => {
        const col = getAccentColor(r);
        const early = isEarlyGem(r);
        const health = getHealthStatus(r);
        const trend = getTrendSeries(r);
        const maxT = Math.max(...trend, 1);
        const pts = trend
          .map((v, i) => `${(i / Math.max(1, trend.length - 1)) * 80},${22 - (v / maxT) * 18}`)
          .join(" ");
        const isSel = r.repo_id === selectedId;

        return (
          <button
            key={r.repo_id}
            type="button"
            onClick={() => onSelect(r)}
            style={{
              background: isSel ? "var(--surface-2)" : "var(--surface)",
              border: `1px solid ${isSel ? "var(--sky)" : "var(--border)"}`,
              borderRadius: "9px",
              padding: "12px",
              cursor: "pointer",
              display: "flex",
              flexDirection: "column",
              gap: "8px",
              textAlign: "left",
              transition: "border-color 0.14s ease, transform 0.14s ease",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", width: "100%" }}>
              <span
                className="mono"
                style={{
                  fontSize: "9px",
                  padding: "1px 5px",
                  borderRadius: "3px",
                  background: "rgba(0,0,0,0.35)",
                  border: `1px solid ${col}44`,
                  color: col,
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "4px",
                }}
              >
                {health !== "Healthy" && (
                  <span
                    title={`${health} maintainer health`}
                    style={{
                      width: "6px",
                      height: "6px",
                      borderRadius: "50%",
                      background: health === "Critical" ? "#f85149" : "var(--amber)",
                    }}
                  />
                )}
                {early ? "EARLY GEM" : "BREAKOUT"}
              </span>
              <span className="mono" style={{ fontSize: "11px", color: "var(--dim)" }}>
                {getCanonicalCategory(r)}
              </span>
            </div>

            <div style={{ width: "100%", minWidth: 0 }}>
              <div
                className="mono"
                style={{
                  fontSize: "11px",
                  color: "var(--muted)",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {r.owner}/
              </div>
              <div
                className="mono"
                style={{
                  fontSize: "14px",
                  fontWeight: 700,
                  color: "#fff",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                  whiteSpace: "nowrap",
                }}
              >
                {r.name}
              </div>
            </div>

            <div
              style={{
                fontSize: "11.5px",
                color: "var(--muted)",
                lineHeight: 1.4,
                flex: 1,
                display: "-webkit-box",
                WebkitLineClamp: 2,
                WebkitBoxOrient: "vertical",
                overflow: "hidden",
              }}
            >
              {r.description || "Accelerating 7-day GitHub momentum signal."}
            </div>

            <div
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "flex-end",
                paddingTop: "6px",
                borderTop: "1px solid var(--border)",
                width: "100%",
              }}
            >
              <div>
                <div className="mono" style={{ fontSize: "14px", fontWeight: 700, color: col }}>
                  {formatVelocity(getDailyVelocity(r))}
                </div>
                <div className="mono" style={{ fontSize: "10.5px", color: "var(--dim)" }}>
                  {formatStars(r.stars)}★ · Score {getRadarScore(r)}
                </div>
              </div>
              <svg width="80" height="24" aria-hidden="true">
                <polyline fill="none" stroke={col} strokeWidth="1.6" points={pts} />
              </svg>
            </div>
          </button>
        );
      })}
    </div>
  );
}
