"use client";

import React, { useEffect, useRef, useState } from "react";
import type { RaceMode } from "@/lib/breakoutRaceMath";
import { formatAsOfTimestamp } from "@/lib/formatters";
import {
  RADAR_VERTICALS,
  RadarSortKey,
  RadarStage,
  SORT_OPTIONS,
  STAGE_OPTIONS,
} from "./radarConstants";

interface RadarHeaderProps {
  signalCount: number;
  updatedAt: string | null;
  stage: RadarStage;
  onStageChange: (stage: RadarStage) => void;
  vertical: string;
  onVerticalChange: (vertical: string) => void;
  verticalCounts: Record<string, number>;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  searchInputRef: React.RefObject<HTMLInputElement | null>;
  sortBy: RadarSortKey;
  onSortChange: (sort: RadarSortKey) => void;
  onExportCSV: () => void;
  onExportJSON: () => void;
  hasRows: boolean;
  chartMode: RaceMode;
  onChartModeChange: (mode: RaceMode) => void;
}

export function RadarHeader({
  signalCount,
  updatedAt,
  stage,
  onStageChange,
  vertical,
  onVerticalChange,
  verticalCounts,
  searchQuery,
  onSearchChange,
  searchInputRef,
  sortBy,
  onSortChange,
  onExportCSV,
  onExportJSON,
  hasRows,
  chartMode,
  onChartModeChange,
}: RadarHeaderProps) {
  const [exportOpen, setExportOpen] = useState(false);
  const [scoreInfoOpen, setScoreInfoOpen] = useState(false);
  const [canScrollRight, setCanScrollRight] = useState(false);
  const [copyState, setCopyState] = useState<"idle" | "copying" | "copied">("idle");
  const exportRef = useRef<HTMLDivElement>(null);
  const scoreInfoRef = useRef<HTMLDivElement>(null);
  const chipRailRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = chipRailRef.current;
    if (!el) return;
    const updateScrollMask = () => {
      setCanScrollRight(el.scrollLeft + el.clientWidth < el.scrollWidth - 2);
    };
    updateScrollMask();
    el.addEventListener("scroll", updateScrollMask, { passive: true });
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(updateScrollMask) : null;
    ro?.observe(el);
    return () => {
      el.removeEventListener("scroll", updateScrollMask);
      ro?.disconnect();
    };
  }, [verticalCounts, stage]);

  useEffect(() => {
    const onOpenMethodology = () => setScoreInfoOpen(true);
    window.addEventListener("repodar:open-methodology", onOpenMethodology);
    return () => window.removeEventListener("repodar:open-methodology", onOpenMethodology);
  }, []);

  useEffect(() => {
    if (!exportOpen && !scoreInfoOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (exportRef.current && !exportRef.current.contains(e.target as Node)) {
        setExportOpen(false);
      }
      if (scoreInfoRef.current && !scoreInfoRef.current.contains(e.target as Node)) {
        setScoreInfoOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setExportOpen(false);
        setScoreInfoOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [exportOpen, scoreInfoOpen]);

  const updatedMs = updatedAt ? Date.parse(updatedAt) : NaN;
  const diffMs = Number.isFinite(updatedMs) ? Math.max(0, Date.now() - updatedMs) : NaN;
  const relativeUpdated = Number.isFinite(diffMs)
    ? diffMs < 60 * 60 * 1000
      ? `${Math.max(1, Math.floor(diffMs / 60_000))}m ago`
      : diffMs < 24 * 60 * 60 * 1000
        ? `${Math.floor(diffMs / 3_600_000)}h ago`
        : `${Math.floor(diffMs / 86_400_000)}d ago`
    : "recently";
  const isStale = Number.isFinite(diffMs) && diffMs > 6 * 60 * 60 * 1000;
  const absoluteUtc = updatedAt ? formatAsOfTimestamp(updatedAt) : undefined;

  return (
    <header style={{ display: "flex", flexDirection: "column", gap: "10px" }}>
      {/* Compact Headline + Trust Line */}
      <div style={{ display: "flex", flexDirection: "column", gap: "3px" }}>
        <h1
          style={{
            margin: 0,
            fontFamily: "var(--font-sans)",
            fontSize: "20px",
            fontWeight: 600,
            letterSpacing: "-0.02em",
            lineHeight: 1.2,
            color: "var(--text-primary)",
          }}
        >
          Repos accelerating before they hit Trending.
        </h1>

        <div
          ref={scoreInfoRef}
          style={{
            position: "relative",
            display: "flex",
            alignItems: "center",
            gap: "6px",
            flexWrap: "wrap",
            fontFamily: "var(--font-mono)",
            fontSize: "11.5px",
            color: "var(--text-muted)",
            fontVariantNumeric: "tabular-nums",
          }}
        >
          <span
            title={absoluteUtc}
            style={{
              color: isStale ? "#f59e0b" : undefined,
            }}
          >
            {isStale ? `Data delayed · Updated ${relativeUpdated}` : `Updated ${relativeUpdated}`}
          </span>
          <span>· {signalCount} repos · 7d window ·</span>
          <button
            type="button"
            onClick={() => setScoreInfoOpen((o) => !o)}
            style={{
              background: "none",
              border: "none",
              padding: 0,
              color: "var(--text-secondary)",
              fontFamily: "var(--font-mono)",
              fontSize: "11.5px",
              cursor: "pointer",
              textDecoration: "underline",
              textUnderlineOffset: "3px",
            }}
          >
            How the score works ↗
          </button>

          {scoreInfoOpen && (
            <div
              role="dialog"
              aria-label="How the breakout score works"
              style={{
                position: "absolute",
                top: "calc(100% + 6px)",
                left: 0,
                width: "min(380px, calc(100vw - 32px))",
                background: "var(--bg-surface)",
                border: "1px solid var(--border)",
                borderRadius: "8px",
                padding: "12px 14px",
                zIndex: 50,
                display: "flex",
                flexDirection: "column",
                gap: "6px",
                fontFamily: "var(--font-sans)",
                fontSize: "12px",
                color: "var(--text-secondary)",
                lineHeight: 1.45,
              }}
            >
              <div style={{ fontWeight: 600, color: "var(--text-primary)" }}>
                Breakout Race &amp; Percentile Formula
              </div>
              <div>
                <strong style={{ color: "var(--text-primary)" }}>3d/4d Acceleration:</strong>{" "}
                <span style={{ fontFamily: "var(--font-mono)", fontSize: "11px" }}>
                  avg(last 3d) / max(avg(prior 4d), 1)
                </span>
              </div>
              <div>
                <strong style={{ color: "var(--text-primary)" }}>Stage Percentile (0–100):</strong>{" "}
                Rank of each repo&apos;s composite breakout score (acceleration, 7d velocity, consistency, and novelty) within the active stage.
              </div>
              <div>
                <strong style={{ color: "var(--text-primary)" }}>Sustainability:</strong>{" "}
                Maintenance health from contributor growth, issue close rate, release cadence, and fork ratio.
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Row 1: Stage Tabs (left) + Filter / Sort / Export (right) */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "12px",
          flexWrap: "wrap",
        }}
      >
        <div
          role="tablist"
          aria-label="Signal mode"
            style={{
              display: "inline-flex",
              alignItems: "center",
              padding: "2px",
              background: "var(--bg-surface)",
              border: "1px solid var(--border)",
              borderRadius: "6px",
              flexShrink: 0,
            }}
          >
            {STAGE_OPTIONS.map((opt) => {
              const active = stage === opt.key;
              return (
                <button
                  key={opt.key}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => onStageChange(opt.key)}
                  style={{
                    height: "24px",
                    padding: "0 9px",
                    borderRadius: "4px",
                    border: "none",
                    background: active ? "var(--bg-elevated)" : "transparent",
                    color: active ? "var(--text-primary)" : "var(--text-muted)",
                    fontSize: "12px",
                    fontWeight: active ? 600 : 500,
                    fontFamily: "var(--font-sans)",
                    cursor: "pointer",
                    whiteSpace: "nowrap",
                  }}
                >
                  {opt.label}
                </button>
              );
            })}
          </div>

        {/* Right: Search (/) + Sort + Export ▾ */}
        <div style={{ display: "flex", alignItems: "center", gap: "6px", flexShrink: 0 }}>
          <div style={{ position: "relative", width: "175px" }}>
            <input
              ref={searchInputRef}
              type="text"
              value={searchQuery}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="Filter repos…"
              aria-label="Filter repositories"
              style={{
                width: "100%",
                height: "28px",
                padding: "0 26px 0 10px",
                borderRadius: "6px",
                border: "1px solid var(--border)",
                background: "var(--bg-surface)",
                color: "var(--text-primary)",
                fontSize: "12px",
                fontFamily: "var(--font-sans)",
                outline: "none",
              }}
            />
            {searchQuery ? (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => onSearchChange("")}
                style={{
                  position: "absolute",
                  right: "6px",
                  top: "50%",
                  transform: "translateY(-50%)",
                  background: "none",
                  border: "none",
                  color: "var(--text-muted)",
                  cursor: "pointer",
                  fontSize: "13px",
                  lineHeight: 1,
                }}
              >
                ×
              </button>
            ) : (
              <span
                style={{
                  position: "absolute",
                  right: "7px",
                  top: "50%",
                  transform: "translateY(-50%)",
                  fontFamily: "var(--font-mono)",
                  fontSize: "10px",
                  color: "var(--text-muted)",
                  border: "1px solid var(--border)",
                  borderRadius: "3px",
                  padding: "0 4px",
                  lineHeight: "15px",
                  pointerEvents: "none",
                }}
              >
                /
              </span>
            )}
          </div>

          <select
            aria-label="Sort signals"
            value={sortBy}
            onChange={(e) => onSortChange(e.target.value as RadarSortKey)}
            style={{
              height: "28px",
              padding: "0 8px",
              borderRadius: "6px",
              border: "1px solid var(--border)",
              background: "var(--bg-surface)",
              color: "var(--text-primary)",
              fontSize: "12px",
              fontFamily: "var(--font-sans)",
              outline: "none",
              cursor: "pointer",
            }}
          >
            {SORT_OPTIONS.map((opt) => (
              <option key={opt.key} value={opt.key}>
                {opt.label}
              </option>
            ))}
          </select>

          <div ref={exportRef} style={{ position: "relative" }}>
            <button
              type="button"
              disabled={!hasRows}
              onClick={() => setExportOpen((o) => !o)}
              style={{
                height: "28px",
                padding: "0 10px",
                borderRadius: "6px",
                border: "1px solid var(--border)",
                background: "var(--bg-surface)",
                color: hasRows ? "var(--text-secondary)" : "var(--text-muted)",
                fontFamily: "var(--font-sans)",
                fontSize: "12px",
                fontWeight: 500,
                cursor: hasRows ? "pointer" : "not-allowed",
                display: "inline-flex",
                alignItems: "center",
                gap: "5px",
                opacity: hasRows ? 1 : 0.5,
              }}
            >
              <span>Export</span>
              <span style={{ fontSize: "10px", opacity: 0.7 }}>▾</span>
            </button>

            {exportOpen && (
              <div
                style={{
                  position: "absolute",
                  right: 0,
                  top: "calc(100% + 4px)",
                  minWidth: "132px",
                  background: "var(--bg-surface)",
                  border: "1px solid var(--border)",
                  borderRadius: "6px",
                  padding: "4px",
                  zIndex: 40,
                }}
              >
                <button
                  type="button"
                  onClick={() => {
                    setExportOpen(false);
                    onExportCSV();
                  }}
                  style={{
                    width: "100%",
                    textAlign: "left",
                    padding: "6px 10px",
                    borderRadius: "4px",
                    border: "none",
                    background: "transparent",
                    color: "var(--text-secondary)",
                    fontSize: "12px",
                    fontFamily: "var(--font-sans)",
                    cursor: "pointer",
                  }}
                >
                  Download CSV
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setExportOpen(false);
                    onExportJSON();
                  }}
                  style={{
                    width: "100%",
                    textAlign: "left",
                    padding: "6px 10px",
                    borderRadius: "4px",
                    border: "none",
                    background: "transparent",
                    color: "var(--text-secondary)",
                    fontSize: "12px",
                    fontFamily: "var(--font-sans)",
                    cursor: "pointer",
                  }}
                >
                  Download JSON
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Row 2: Dedicated Full-Width Vertical Chip Rail + Chart Mode & Copy Card */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          gap: "12px",
          width: "100%",
        }}
      >
        <div
          ref={chipRailRef}
          className="scroll-selector"
          style={{
            display: "flex",
            alignItems: "center",
            gap: "6px",
            flex: "1 1 auto",
            minWidth: 0,
            overflowX: "auto",
            padding: "2px 0",
            maskImage: canScrollRight
              ? "linear-gradient(to right, black calc(100% - 28px), transparent 100%)"
              : undefined,
            WebkitMaskImage: canScrollRight
              ? "linear-gradient(to right, black calc(100% - 28px), transparent 100%)"
              : undefined,
          }}
        >
          {RADAR_VERTICALS.map((v) => {
            const active = vertical === v.key;
            const count = verticalCounts[v.key];
            if (v.key !== "all" && typeof count === "number" && count < 10 && !active) {
              return null;
            }
          return (
            <button
              key={v.key}
              type="button"
              onClick={() => onVerticalChange(v.key)}
              style={{
                height: "26px",
                padding: "0 10px",
                borderRadius: "14px",
                border: `1px solid ${active ? "var(--text-primary)" : "var(--border)"}`,
                background: active ? "rgba(255, 255, 255, 0.08)" : "var(--bg-surface)",
                color: active ? "var(--text-primary)" : "var(--text-secondary)",
                fontSize: "11.5px",
                fontWeight: active ? 600 : 500,
                fontFamily: "var(--font-sans)",
                cursor: "pointer",
                whiteSpace: "nowrap",
                display: "inline-flex",
                alignItems: "center",
                gap: "5px",
                flexShrink: 0,
              }}
            >
              <span>{v.label}</span>
              {typeof count === "number" && (
                <span
                  style={{
                    fontFamily: "var(--font-mono)",
                    fontSize: "10.5px",
                    fontVariantNumeric: "tabular-nums",
                    color: active ? "var(--text-secondary)" : "var(--text-muted)",
                  }}
                >
                  {count}
                </span>
              )}
            </button>
          );
        })}
        </div>

        {/* Right: Daily | Cumulative toggle + Copy card */}
        <div style={{ display: "flex", alignItems: "center", gap: "8px", flexShrink: 0 }}>
          <div
            role="group"
            aria-label="Chart value mode"
            style={{
              display: "inline-flex",
              alignItems: "center",
              padding: "2px",
              background: "var(--bg-surface)",
              border: "1px solid var(--border)",
              borderRadius: "5px",
            }}
          >
            {(["daily", "cumulative"] as const).map((m) => {
              const active = chartMode === m;
              return (
                <button
                  key={m}
                  type="button"
                  onClick={() => onChartModeChange(m)}
                  style={{
                    height: "20px",
                    padding: "0 8px",
                    borderRadius: "3px",
                    border: "none",
                    background: active ? "var(--bg-elevated)" : "transparent",
                    color: active ? "var(--text-primary)" : "var(--text-muted)",
                    fontFamily: "var(--font-mono)",
                    fontSize: "10.5px",
                    fontWeight: active ? 600 : 500,
                    cursor: "pointer",
                  }}
                >
                  {m === "daily" ? "Daily" : "Cumulative"}
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={async () => {
              if (copyState === "copying") return;
              setCopyState("copying");
              const url = `/api/og/radar?stage=${encodeURIComponent(stage)}&vertical=${encodeURIComponent(vertical)}`;
              try {
                const res = await fetch(url);
                if (!res.ok) throw new Error("Failed to render card");
                const blob = await res.blob();
                if (typeof ClipboardItem !== "undefined" && navigator.clipboard?.write) {
                  await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
                } else {
                  const objUrl = URL.createObjectURL(blob);
                  const a = document.createElement("a");
                  a.href = objUrl;
                  a.download = `repodar-radar-${stage}.png`;
                  a.click();
                  URL.revokeObjectURL(objUrl);
                }
                setCopyState("copied");
                setTimeout(() => setCopyState("idle"), 2000);
              } catch {
                setCopyState("idle");
              }
            }}
            style={{
              height: "26px",
              padding: "0 10px",
              borderRadius: "5px",
              border: "1px solid var(--border)",
              background: "transparent",
              color: copyState === "copied" ? "var(--text-primary)" : "var(--text-muted)",
              fontFamily: "var(--font-mono)",
              fontSize: "11px",
              cursor: "pointer",
              whiteSpace: "nowrap",
            }}
          >
            {copyState === "copied" ? "Copied" : copyState === "copying" ? "Copying..." : "Copy card"}
          </button>
        </div>
      </div>
    </header>
  );
}
