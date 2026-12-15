"use client";

import React from "react";
import { RADAR_VERTICALS } from "@/lib/radarConstants";

interface RadarFilterRowProps {
  vertical: string;
  onVerticalChange: (v: string) => void;
  counts: Record<string, number>;
}

export function RadarFilterRow({
  vertical,
  onVerticalChange,
  counts,
}: RadarFilterRowProps) {
  return (
    <div
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
        gap: "10px",
        flexWrap: "wrap",
        flexShrink: 0,
      }}
    >
      <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
        {RADAR_VERTICALS.map((v) => {
          const cnt = counts[v.key] ?? 0;
          if (v.key !== "all" && cnt === 0) return null;
          const active = vertical === v.key;
          return (
            <button
              key={v.key}
              type="button"
              onClick={() => onVerticalChange(v.key)}
              style={{
                background: active ? "var(--text)" : "var(--rail)",
                border: `1px solid ${active ? "var(--text)" : "var(--border)"}`,
                color: active ? "#090a0d" : "var(--muted)",
                fontWeight: active ? 600 : 400,
                fontSize: "11.5px",
                padding: "4px 10px",
                borderRadius: "999px",
                cursor: "pointer",
              }}
            >
              {v.label}{" "}
              <span className="mono" style={{ opacity: 0.65 }}>
                {cnt}
              </span>
            </button>
          );
        })}
      </div>

      <div style={{ display: "flex", gap: "12px", fontSize: "11px", color: "var(--muted)", flexWrap: "wrap" }}>
        <span style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}>
          <span
            style={{ width: "8px", height: "8px", borderRadius: "2px", background: "var(--emerald)" }}
          />
          Breakout (Intensity = Velocity)
        </span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}>
          <span
            style={{ width: "8px", height: "8px", borderRadius: "2px", background: "var(--violet)" }}
          />
          Early Gem (&lt;1k★)
        </span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}>
          <span
            style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--amber)" }}
          />
          Caution
        </span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: "5px" }}>
          <span
            style={{ width: "6px", height: "6px", borderRadius: "50%", background: "#f85149" }}
          />
          Critical
        </span>
      </div>
    </div>
  );
}
