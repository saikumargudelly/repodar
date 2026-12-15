"use client";

import React from "react";
import { STAGE_OPTIONS, type RadarStage } from "@/lib/radarConstants";
import type { RadarViewMode } from "@/lib/radarAdapter";

interface RadarTopBarProps {
  stage: RadarStage;
  onStageChange: (stage: RadarStage) => void;
  view: RadarViewMode;
  onViewChange: (view: RadarViewMode) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  searchInputRef: React.RefObject<HTMLInputElement | null>;
}

const VIEW_OPTIONS: { key: RadarViewMode; label: string }[] = [
  { key: "map", label: "Momentum Map" },
  { key: "cards", label: "Cards" },
  { key: "table", label: "Table" },
];

export function RadarTopBar({
  stage,
  onStageChange,
  view,
  onViewChange,
  searchQuery,
  onSearchChange,
  searchInputRef,
}: RadarTopBarProps) {
  return (
    <header
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: "flex-end",
        gap: "12px",
        flexWrap: "wrap",
        flexShrink: 0,
      }}
    >
      <div>
        <h1
          style={{
            fontSize: "20px",
            fontWeight: 650,
            letterSpacing: "-0.4px",
            display: "flex",
            alignItems: "center",
            gap: "10px",
            margin: 0,
            color: "var(--text)",
          }}
        >
          Breakout Radar
          <span
            className="mono"
            style={{
              fontSize: "10px",
              fontWeight: 600,
              color: "var(--emerald)",
              background: "rgba(52, 211, 153, 0.1)",
              border: "1px solid rgba(52, 211, 153, 0.25)",
              padding: "2px 7px",
              borderRadius: "999px",
              display: "inline-flex",
              alignItems: "center",
              gap: "5px",
            }}
          >
            <span
              style={{
                width: "5px",
                height: "5px",
                borderRadius: "50%",
                background: "var(--emerald)",
              }}
            />
            LIVE 7D PULSE
          </span>
        </h1>
        <div style={{ fontSize: "12px", color: "var(--muted)", marginTop: "3px" }}>
          Size = Daily Star Velocity · Color = Stage &amp; Maintainer Health · Excludes &gt;25k★ Mega-Repos
        </div>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
        <div className="radar-seg" role="group" aria-label="Signal Stage">
          {STAGE_OPTIONS.map((opt) => (
            <button
              key={opt.key}
              type="button"
              className={stage === opt.key ? "active" : undefined}
              onClick={() => onStageChange(opt.key)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <div className="radar-seg" role="group" aria-label="Visualization View">
          {VIEW_OPTIONS.map((opt) => (
            <button
              key={opt.key}
              type="button"
              className={view === opt.key ? "active" : undefined}
              onClick={() => onViewChange(opt.key)}
            >
              {opt.label}
            </button>
          ))}
        </div>

        <input
          ref={searchInputRef}
          type="text"
          value={searchQuery}
          onChange={(e) => onSearchChange(e.target.value)}
          placeholder="Filter repos... (/)"
          aria-label="Filter repositories"
          style={{
            background: "var(--rail)",
            border: "1px solid var(--border)",
            color: "var(--text)",
            fontSize: "12px",
            padding: "6px 10px",
            borderRadius: "7px",
            width: "175px",
            outline: "none",
          }}
        />
      </div>
    </header>
  );
}
