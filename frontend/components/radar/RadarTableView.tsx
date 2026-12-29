"use client";

import React, { useMemo, useState } from "react";
import type { RadarRepo } from "@/lib/api";
import {
  formatStars,
  formatVelocity,
  getAccentColor,
  getCanonicalCategory,
  getDailyVelocity,
  getHealthStatus,
  getRadarScore,
  isEarlyGem,
} from "@/lib/radarAdapter";

export type TableSortColumn = "vel" | "stars" | "score" | "health";
export type SortDirection = "asc" | "desc";

interface RadarTableViewProps {
  repos: RadarRepo[];
  selectedId: string | null;
  onSelect: (repo: RadarRepo) => void;
}

export function RadarTableView({
  repos,
  selectedId,
  onSelect,
}: RadarTableViewProps) {
  const [sortCol, setSortCol] = useState<TableSortColumn>("vel");
  const [sortDir, setSortDir] = useState<SortDirection>("desc");

  const handleSort = (col: TableSortColumn) => {
    if (sortCol === col) {
      setSortDir((prev) => (prev === "desc" ? "asc" : "desc"));
    } else {
      setSortCol(col);
      setSortDir("desc");
    }
  };

  const sortedRepos = useMemo(() => {
    const copy = [...repos];
    copy.sort((a, b) => {
      let cmp = 0;
      if (sortCol === "vel") {
        cmp = getDailyVelocity(a) - getDailyVelocity(b);
      } else if (sortCol === "stars") {
        cmp = a.stars - b.stars;
      } else if (sortCol === "score") {
        cmp = getRadarScore(a) - getRadarScore(b);
      } else {
        const ha = getHealthStatus(a) === "Healthy" ? 1 : 0;
        const hb = getHealthStatus(b) === "Healthy" ? 1 : 0;
        cmp = ha - hb || (a.sustainability_score ?? 0) - (b.sustainability_score ?? 0);
      }
      return sortDir === "desc" ? -cmp : cmp;
    });
    return copy;
  }, [repos, sortCol, sortDir]);

  const sortIndicator = (col: TableSortColumn) => {
    if (sortCol !== col) return <span style={{ opacity: 0.3, marginLeft: "4px" }}>↕</span>;
    return <span style={{ color: "var(--sky)", marginLeft: "4px" }}>{sortDir === "desc" ? "▼" : "▲"}</span>;
  };

  const thStyle: React.CSSProperties = {
    textAlign: "left",
    fontSize: "12px",
    color: "var(--dim)",
    padding: "10px 12px",
    borderBottom: "1px solid var(--border)",
    letterSpacing: "0.6px",
    position: "sticky",
    top: 0,
    background: "var(--surface)",
    zIndex: 2,
  };

  const numThStyle: React.CSSProperties = {
    ...thStyle,
    textAlign: "right",
    cursor: "pointer",
    userSelect: "none",
  };

  return (
    <div
      style={{
        background: "var(--surface)",
        border: "1px solid var(--border)",
        borderRadius: "10px",
        overflow: "auto",
        flex: 1,
      }}
    >
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            <th className="mono" style={thStyle}>
              REPOSITORY
            </th>
            <th className="mono" style={thStyle}>
              STAGE
            </th>
            <th
              className="mono"
              style={{
                ...numThStyle,
                color: sortCol === "vel" ? "var(--text)" : "var(--dim)",
              }}
              onClick={() => handleSort("vel")}
            >
              VELOCITY{sortIndicator("vel")}
            </th>
            <th
              className="mono"
              style={{
                ...numThStyle,
                color: sortCol === "stars" ? "var(--text)" : "var(--dim)",
              }}
              onClick={() => handleSort("stars")}
            >
              STARS{sortIndicator("stars")}
            </th>
            <th
              className="mono"
              style={{
                ...numThStyle,
                color: sortCol === "score" ? "var(--text)" : "var(--dim)",
              }}
              onClick={() => handleSort("score")}
            >
              SCORE{sortIndicator("score")}
            </th>
            <th
              className="mono"
              style={{
                ...numThStyle,
                color: sortCol === "health" ? "var(--text)" : "var(--dim)",
              }}
              onClick={() => handleSort("health")}
            >
              HEALTH{sortIndicator("health")}
            </th>
          </tr>
        </thead>
        <tbody>
          {sortedRepos.map((r) => {
            const col = getAccentColor(r);
            const early = isEarlyGem(r);
            const health = getHealthStatus(r);
            const isSel = r.repo_id === selectedId;

            return (
              <tr
                key={r.repo_id}
                onClick={() => onSelect(r)}
                style={{
                  borderBottom: "1px solid rgba(255,255,255,0.04)",
                  cursor: "pointer",
                  background: isSel ? "rgba(56,189,248,0.07)" : "transparent",
                }}
              >
                <td style={{ padding: "10px 12px", fontSize: "12.5px" }}>
                  <span className="mono" style={{ color: "var(--muted)" }}>
                    {r.owner}/
                  </span>
                  <b className="mono" style={{ color: "#fff" }}>
                    {r.name}
                  </b>
                  <span style={{ fontSize: "12px", color: "var(--dim)", marginLeft: "6px" }}>
                    {getCanonicalCategory(r)}
                  </span>
                </td>
                <td style={{ padding: "10px 12px" }}>
                  <span
                    className="mono"
                    style={{
                      fontSize: "12px",
                      padding: "2px 6px",
                      borderRadius: "3px",
                      background: "rgba(0,0,0,0.35)",
                      border: `1px solid ${col}44`,
                      color: col,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {early ? "EARLY GEM" : "BREAKOUT"}
                  </span>
                </td>
                <td
                  className="mono"
                  style={{
                    padding: "10px 12px",
                    fontSize: "12.5px",
                    textAlign: "right",
                    color: col,
                    fontWeight: 700,
                  }}
                >
                  {formatVelocity(getDailyVelocity(r))}
                </td>
                <td
                  className="mono"
                  style={{ padding: "10px 12px", fontSize: "12.5px", textAlign: "right" }}
                >
                  {formatStars(r.stars)}★
                </td>
                <td
                  className="mono"
                  style={{ padding: "10px 12px", fontSize: "12.5px", textAlign: "right" }}
                >
                  {getRadarScore(r)}
                </td>
                <td
                  className="mono"
                  style={{
                    padding: "10px 12px",
                    fontSize: "12.5px",
                    textAlign: "right",
                    color:
                      health === "Healthy"
                        ? "var(--emerald)"
                        : health === "Critical"
                          ? "#f85149"
                          : "var(--amber)",
                  }}
                >
                  {health}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
