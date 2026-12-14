"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import type { RadarRepo } from "@/lib/api";
import { computeBreakoutRaceLayout, RaceMode, RaceSeries, RaceStage } from "@/lib/breakoutRaceMath";
import { formatVelocity } from "@/lib/formatters";

interface BreakoutRaceProps {
  repos: RadarRepo[];
  stage: RaceStage;
  vertical: string;
  mode?: RaceMode;
  isLoading?: boolean;
  hoveredRepoId: string | null;
  selectedRepoId: string | null;
  onHoverRepo: (repoId: string | null) => void;
  onSelectRepo: (repo: RadarRepo) => void;
  onSwitchToAll: () => void;
}

const CHART_HEIGHT = 250;
const DAY_LABELS = ["6d ago", "5d ago", "4d ago", "3d ago", "2d ago", "Yesterday", "Today"] as const;

function formatFactualClauses(repo: RadarRepo): string {
  const clauses: string[] = [];
  if (typeof repo.acceleration_ratio === "number" && repo.acceleration_ratio > 0) {
    clauses.push(`${repo.acceleration_ratio.toFixed(1)}× velocity vs 7d ago`);
  }
  if (typeof repo.new_contributors_7d === "number" && repo.new_contributors_7d > 0) {
    clauses.push(`${repo.new_contributors_7d} new ${repo.new_contributors_7d === 1 ? "contributor" : "contributors"}`);
  }
  if (repo.latest_release_tag && typeof repo.latest_release_days_ago === "number") {
    clauses.push(`${repo.latest_release_tag} released ${repo.latest_release_days_ago}d ago`);
  }
  return clauses.join(" · ");
}

export function BreakoutRace({
  repos,
  stage,
  vertical,
  mode: controlledMode,
  isLoading = false,
  hoveredRepoId,
  selectedRepoId,
  onHoverRepo,
  onSelectRepo,
  onSwitchToAll,
}: BreakoutRaceProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(960);
  const [isMobile, setIsMobile] = useState(false);
  const [tappedSeries, setTappedSeries] = useState<RaceSeries | null>(null);
  const mode: RaceMode = controlledMode ?? "daily";
  const [pinnedRepoId, setPinnedRepoId] = useState<string | null>(null);
  const [scrubDayIndex, setScrubDayIndex] = useState<number | null>(null);

  useEffect(() => {
    if (!pinnedRepoId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopImmediatePropagation();
        setPinnedRepoId(null);
      }
    };
    window.addEventListener("keydown", onKeyDown, true);
    return () => window.removeEventListener("keydown", onKeyDown, true);
  }, [pinnedRepoId]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const update = () => {
      const w = el.clientWidth;
      if (w > 0) setWidth(w);
      setIsMobile(window.innerWidth < 768);
    };
    update();
    if (typeof ResizeObserver === "undefined") {
      window.addEventListener("resize", update);
      return () => window.removeEventListener("resize", update);
    }
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const margin = useMemo(
    () => ({
      top: 16,
      right: isMobile ? 92 : 180,
      bottom: 26,
      left: 40,
    }),
    [isMobile]
  );

  const layout = useMemo(() => {
    return computeBreakoutRaceLayout({
      repos,
      stage,
      mode,
      width,
      height: CHART_HEIGHT,
      margin,
      maxLines: isMobile ? 5 : 8,
      minLabelGap: 14,
    });
  }, [repos, stage, mode, width, margin, isMobile]);

  const activeRepoId = pinnedRepoId ?? tappedSeries?.repo.repo_id ?? hoveredRepoId ?? selectedRepoId;
  const activeSeries = useMemo(
    () => (activeRepoId ? layout.series.find((s) => s.repo.repo_id === activeRepoId) ?? null : null),
    [layout.series, activeRepoId]
  );
  const scrubTargetSeries = activeSeries ?? layout.series[0] ?? null;

  return (
    <section
      aria-label="7-Day Breakout Race"
      style={{
        width: "100%",
        display: "flex",
        flexDirection: "column",
        gap: "6px",
      }}
    >
      {/* Pure Responsive SVG Canvas (no card border) */}
      <div
        ref={containerRef}
        style={{
          position: "relative",
          width: "100%",
          height: `${CHART_HEIGHT}px`,
          userSelect: "none",
        }}
      >
        {isLoading ? (
          <svg width={width} height={CHART_HEIGHT} aria-label="Loading breakout race">
            {[0.25, 0.5, 0.75].map((r, idx) => (
              <line
                key={idx}
                x1={margin.left}
                y1={CHART_HEIGHT * r}
                x2={width - margin.right}
                y2={CHART_HEIGHT * r}
                stroke="var(--border)"
                strokeWidth={1}
                opacity={0.45}
              />
            ))}
            {[0.3, 0.45, 0.6].map((r, idx) => (
              <path
                key={`skel-${idx}`}
                d={`M${margin.left},${CHART_HEIGHT * (r + 0.12)} C${width * 0.35},${CHART_HEIGHT * (r + 0.08)} ${width * 0.55},${CHART_HEIGHT * r} ${width - margin.right},${CHART_HEIGHT * (r - 0.1)}`}
                fill="none"
                stroke="#3f3f46"
                strokeWidth={1.5}
                opacity={0.5}
              />
            ))}
          </svg>
        ) : layout.series.length < 3 ? (
          <div
            style={{
              height: `${CHART_HEIGHT}px`,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: "10px",
              borderTop: "1px solid var(--border)",
              borderBottom: "1px solid var(--border)",
            }}
          >
            <span style={{ fontSize: "13px", color: "var(--text-secondary)", fontFamily: "var(--font-sans)" }}>
              {layout.fullHistoryCount < 3 && layout.maxAvailableDays < 7
                ? `Collecting history. Check back in ${Math.max(1, 7 - layout.maxAvailableDays)} days.`
                : "No repos clear the velocity floor yet"}
            </span>
            {stage !== "all" && (
              <button
                type="button"
                onClick={onSwitchToAll}
                className="btn-cyber btn-cyber-cyan"
                style={{ fontSize: "12px", height: "28px" }}
              >
                View All Signals
              </button>
            )}
          </div>
        ) : (
          <>
            <svg
              width={width}
              height={CHART_HEIGHT}
              style={{ display: "block", overflow: "visible" }}
              onMouseMove={(e) => {
                const rect = e.currentTarget.getBoundingClientRect();
                const relX = e.clientX - rect.left;
                const innerW = Math.max(120, width - margin.left - margin.right);
                if (relX < margin.left - 8 || relX > margin.left + innerW + 8) {
                  if (scrubDayIndex !== null) setScrubDayIndex(null);
                  return;
                }
                const ratio = Math.max(0, Math.min(1, (relX - margin.left) / innerW));
                const idx = Math.round(ratio * 6);
                if (idx !== scrubDayIndex) setScrubDayIndex(idx);
              }}
              onMouseLeave={() => {
                setTappedSeries(null);
                setScrubDayIndex(null);
                onHoverRepo(null);
              }}
            >
              {/* 3 faint horizontal hairline Y ticks (no axis line) */}
              {layout.yTicks.map((t) => (
                <g key={`y-${t.value}`}>
                  <line
                    x1={margin.left}
                    y1={t.y}
                    x2={width - margin.right}
                    y2={t.y}
                    stroke="var(--border)"
                    strokeWidth={1}
                    opacity={0.55}
                  />
                  <text
                    x={margin.left - 8}
                    y={t.y + 3}
                    textAnchor="end"
                    fill="var(--text-muted)"
                    fontSize="10"
                    fontFamily="var(--font-mono)"
                    style={{ fontVariantNumeric: "tabular-nums" }}
                  >
                    {t.label}
                  </text>
                </g>
              ))}

              {/* Trending Zone band — rendered ONLY if real backend value exists */}
              {layout.trendingZoneY !== null && (
                <g>
                  <line
                    x1={margin.left}
                    y1={layout.trendingZoneY}
                    x2={width - margin.right}
                    y2={layout.trendingZoneY}
                    stroke="#52525b"
                    strokeWidth={1}
                    strokeDasharray="4 4"
                  />
                  <text
                    x={margin.left + 6}
                    y={layout.trendingZoneY - 5}
                    fill="#a1a1aa"
                    fontSize="9.5"
                    fontFamily="var(--font-mono)"
                  >
                    Trending zone
                  </text>
                </g>
              )}

              {/* X-axis: ONLY "7d ago" and "Today", zero vertical gridlines */}
              <text
                x={margin.left}
                y={CHART_HEIGHT - 6}
                fill="var(--text-muted)"
                fontSize="10"
                fontFamily="var(--font-mono)"
              >
                7d ago
              </text>
              <text
                x={width - margin.right}
                y={CHART_HEIGHT - 6}
                textAnchor="end"
                fill="var(--text-muted)"
                fontSize="10"
                fontFamily="var(--font-mono)"
              >
                Today
              </text>

              {/* 7-Day Horizontal Scrub Crosshair */}
              {scrubDayIndex !== null && scrubTargetSeries && scrubTargetSeries.points[scrubDayIndex] && (
                <g pointerEvents="none">
                  <line
                    x1={scrubTargetSeries.points[scrubDayIndex].x}
                    y1={margin.top}
                    x2={scrubTargetSeries.points[scrubDayIndex].x}
                    y2={CHART_HEIGHT - margin.bottom}
                    stroke="#52525b"
                    strokeWidth={1}
                    strokeDasharray="3 3"
                  />
                  <circle
                    cx={scrubTargetSeries.points[scrubDayIndex].x}
                    cy={scrubTargetSeries.points[scrubDayIndex].y}
                    r={4}
                    fill="#38BDF8"
                    stroke="#09090b"
                    strokeWidth={1.5}
                  />
                </g>
              )}

              {/* Monotone Cubic Lines + Right-Edge Direct Labels */}
              {layout.series.map((s) => {
                const isTop = s.rank === 1;
                const isActive = activeRepoId === s.repo.repo_id;
                const dimmed = activeRepoId !== null && !isActive;

                const defaultStroke = isTop
                  ? "#ffffff"
                  : s.rank <= 3
                    ? "#a1a1aa"
                    : s.rank <= 6
                      ? "#71717a"
                      : "#52525b";

                const stroke = isActive ? "#38BDF8" : defaultStroke;
                const strokeWidth = isActive ? 2.25 : isTop ? 2 : 1.35;
                const lineOpacity = dimmed ? 0.2 : 1;
                const labelOpacity = dimmed ? 0.38 : 1;
                const labelX = width - margin.right + 10;
                const drawDelayMs = (layout.series.length - s.rank) * 55;
                const shortName = isMobile && s.repo.name.length > 10 ? `${s.repo.name.slice(0, 10)}…` : s.repo.name;
                const rightMetric =
                  mode === "daily"
                    ? `+${Math.round(s.endpointValue)}/d`
                    : `+${Math.round(s.endpointValue).toLocaleString()} in 7d`;
                const labelText = isMobile ? shortName : `${shortName} ${rightMetric}`;

                return (
                  <g
                    key={s.repo.repo_id}
                    tabIndex={0}
                    role="button"
                    aria-label={`${s.repo.owner}/${s.repo.name}, +${Math.round(s.velocity7d)} stars per day, ${s.accelRatio.toFixed(1)}x acceleration`}
                    style={{ cursor: "pointer", outline: "none" }}
                    onMouseEnter={() => onHoverRepo(s.repo.repo_id)}
                    onMouseLeave={() => onHoverRepo(null)}
                    onFocus={() => onHoverRepo(s.repo.repo_id)}
                    onBlur={() => onHoverRepo(null)}
                    onClick={() => {
                      if (isMobile) {
                        setTappedSeries(s);
                        onHoverRepo(s.repo.repo_id);
                      } else if (pinnedRepoId === s.repo.repo_id) {
                        onSelectRepo(s.repo);
                      } else {
                        setPinnedRepoId(s.repo.repo_id);
                      }
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        onSelectRepo(s.repo);
                      }
                    }}
                  >
                    {/* Wide invisible hit target */}
                    <path d={s.path} fill="none" stroke="transparent" strokeWidth={12} />

                    <path
                      d={s.path}
                      fill="none"
                      stroke={stroke}
                      strokeWidth={strokeWidth}
                      strokeLinecap="round"
                      className="race-line-draw"
                      style={{
                        animationDelay: `${drawDelayMs}ms`,
                        opacity: lineOpacity,
                        transition: "opacity 0.12s ease",
                      }}
                    />

                    {isTop && (
                      <circle
                        cx={s.endX}
                        cy={s.endY}
                        r={6}
                        fill="none"
                        stroke="#ffffff"
                        strokeWidth={1.25}
                        className="race-top-pulse"
                        style={{ opacity: lineOpacity }}
                      />
                    )}
                    <circle
                      cx={s.endX}
                      cy={s.endY}
                      r={isTop || isActive ? 3.5 : 2.25}
                      fill={stroke}
                      style={{ opacity: lineOpacity, transition: "opacity 0.12s ease" }}
                    />

                    {/* 1px subtle zinc leader tick */}
                    <line
                      x1={s.endX}
                      y1={s.endY}
                      x2={labelX - 3}
                      y2={s.labelY}
                      stroke="#3f3f46"
                      strokeWidth={1}
                      style={{ opacity: lineOpacity, transition: "opacity 0.12s ease" }}
                    />

                    <text
                      x={labelX}
                      y={s.labelY + 3.5}
                      fill={isActive ? "#38BDF8" : isTop ? "#ffffff" : "#bac3cc"}
                      fontSize="11"
                      fontFamily="var(--font-mono)"
                      fontWeight={isTop || isActive ? 600 : 400}
                      style={{
                        fontVariantNumeric: "tabular-nums",
                        opacity: labelOpacity,
                        transition: "opacity 0.12s ease",
                      }}
                    >
                      {labelText}
                    </text>
                  </g>
                );
              })}
            </svg>

            {/* Hover-Only Factual Tooltip ("Why it's moving" + today's raw, 7d avg, vel + Pin controls) */}
            {(() => {
              const hudSeries = activeSeries;
              if (!hudSeries) return null;
              const isPinned = pinnedRepoId === hudSeries.repo.repo_id;
              const dayIdx = scrubDayIndex ?? 6;
              const dayLabel = DAY_LABELS[dayIdx] ?? "Today";
              const rawDayVal = Math.round(hudSeries.rawDeltas[dayIdx] ?? 0);
              const realRaw = hudSeries.rawDeltas.filter((v): v is number => v !== null && Number.isFinite(v));
              const avg7d = realRaw.length > 0 ? Math.round(realRaw.reduce((a, b) => a + b, 0) / realRaw.length) : 0;
              const clauses = formatFactualClauses(hudSeries.repo);

              return (
                <div
                  role="status"
                  style={{
                    position: "absolute",
                    left: `${margin.left + 8}px`,
                    top: "4px",
                    maxWidth: "calc(100% - 210px)",
                    pointerEvents: isPinned || isMobile ? "auto" : "none",
                    background: "var(--bg-surface)",
                    border: "1px solid var(--border)",
                    borderRadius: "6px",
                    padding: "6px 10px",
                    zIndex: 20,
                    display: "flex",
                    alignItems: "center",
                    gap: "10px",
                    flexWrap: "wrap",
                  }}
                >
                  <span
                    style={{
                      fontFamily: "var(--font-mono)",
                      fontSize: "11.5px",
                      fontWeight: 600,
                      color: "var(--text-primary)",
                    }}
                  >
                    {hudSeries.repo.owner}/{hudSeries.repo.name}
                  </span>
                  <span
                    style={{
                      fontFamily: "var(--font-mono)",
                      fontSize: "11px",
                      color: "#38BDF8",
                      fontVariantNumeric: "tabular-nums",
                    }}
                  >
                    {dayLabel}: +{rawDayVal.toLocaleString()}★ · 7d avg: +{avg7d}/d · vel: +{Math.round(hudSeries.endpointValue)}/d
                  </span>
                  {clauses && (
                    <span
                      style={{
                        fontFamily: "var(--font-mono)",
                        fontSize: "11px",
                        color: "var(--text-secondary)",
                        fontVariantNumeric: "tabular-nums",
                      }}
                    >
                      {clauses}
                    </span>
                  )}
                  {(isPinned || isMobile) && (
                    <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                      <button
                        type="button"
                        onClick={() => onSelectRepo(hudSeries.repo)}
                        style={{
                          fontSize: "11px",
                          fontFamily: "var(--font-sans)",
                          fontWeight: 600,
                          color: "#38BDF8",
                          background: "none",
                          border: "none",
                          padding: 0,
                          cursor: "pointer",
                        }}
                      >
                        Open Dossier →
                      </button>
                      {isPinned && (
                        <button
                          type="button"
                          aria-label="Unpin repo"
                          onClick={() => setPinnedRepoId(null)}
                          style={{
                            fontSize: "13px",
                            lineHeight: 1,
                            color: "var(--text-muted)",
                            background: "none",
                            border: "none",
                            padding: "0 2px",
                            cursor: "pointer",
                          }}
                        >
                          ×
                        </button>
                      )}
                    </div>
                  )}
                </div>
              );
            })()}
          </>
        )}
      </div>

      <style>{`
        .race-line-draw {
          stroke-dasharray: 1200;
          stroke-dashoffset: 1200;
          animation: raceDrawLine 900ms cubic-bezier(0.22, 1, 0.36, 1) forwards;
        }
        .race-top-pulse {
          opacity: 0;
          animation: raceTopPulseOnce 1.1s ease-out 750ms 1 forwards;
        }
        @keyframes raceDrawLine {
          to { stroke-dashoffset: 0; }
        }
        @keyframes raceTopPulseOnce {
          0% { transform: scale(0.8); opacity: 0.9; }
          100% { transform: scale(1.6); opacity: 0; }
        }
        @media (prefers-reduced-motion: reduce) {
          .race-line-draw {
            stroke-dasharray: none;
            stroke-dashoffset: 0;
            animation: none;
          }
          .race-top-pulse {
            animation: none;
            opacity: 0;
          }
        }
      `}</style>
    </section>
  );
}
