"use client";

import React, { useState } from "react";
import Link from "next/link";
import type { RadarRepo } from "@/lib/api";
import { StatusDot } from "@/components/ui/StatusDot";
import {
  formatCompactStars,
  formatRepoAge,
  formatVelocity,
  formatVerticalLabel,
} from "@/lib/formatters";
import {
  getLanguageDotColor,
  getSignalStageBadge,
  RadarStage,
} from "./radarConstants";

interface SignalLedgerProps {
  repos: RadarRepo[];
  stage: RadarStage;
  hoveredRepoId: string | null;
  focusedIndex: number;
  selectedRepoId: string | null;
  compareIds: string[];
  page: number;
  totalPages: number;
  pageOffset: number;
  totalCount: number;
  onPageChange: (page: number) => void;
  onHoverRepo: (repoId: string | null) => void;
  onFocusIndex: (index: number) => void;
  onOpenDossier: (repo: RadarRepo) => void;
  onToggleCompare: (repo: RadarRepo) => void;
  onClearCompare: () => void;
}

function Sparkline({ data, id }: { data?: number[]; id: string }) {
  const pts = (data ?? []).filter((n) => typeof n === "number" && !Number.isNaN(n));
  if (pts.length < 2) {
    return (
      <svg width="68" height="22" viewBox="0 0 68 22" aria-label="Insufficient trend history">
        <line
          x1="4"
          y1="11"
          x2="64"
          y2="11"
          stroke="var(--border)"
          strokeWidth="1.25"
          strokeDasharray="3 3"
        />
      </svg>
    );
  }

  const min = Math.min(...pts);
  const max = Math.max(...pts);
  const span = max - min;

  if (span === 0) {
    return (
      <svg width="68" height="22" viewBox="0 0 68 22" aria-label="Flat 7D trend">
        <line x1="2" y1="11" x2="66" y2="11" stroke="var(--text-muted)" strokeWidth="1.5" opacity={0.6} />
      </svg>
    );
  }

  const w = 68;
  const h = 22;
  const padX = 2;
  const padY = 3;
  const usableW = w - padX * 2;
  const usableH = h - padY * 2;

  const coords = pts.map((val, i) => {
    const x = padX + (i / (pts.length - 1)) * usableW;
    const y = padY + (1 - (val - min) / span) * usableH;
    return [x, y] as const;
  });

  const linePath = coords.map(([x, y], idx) => `${idx === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L${coords[coords.length - 1][0].toFixed(1)},${h} L${coords[0][0].toFixed(1)},${h} Z`;
  const strokeColor = "#a1a1aa";
  const gradId = `spark-grad-${id.replace(/[^a-zA-Z0-9_-]/g, "")}`;

  return (
    <svg width="68" height="22" viewBox="0 0 68 22" aria-label="7D star trajectory">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={strokeColor} stopOpacity={0.08} />
          <stop offset="100%" stopColor={strokeColor} stopOpacity={0} />
        </linearGradient>
      </defs>
      <path d={areaPath} fill={`url(#${gradId})`} />
      <path d={linePath} fill="none" stroke={strokeColor} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function SignalStrengthMeter({ score }: { score: number }) {
  // Breakout scores typically sit in [0, 5+]; map cleanly to 1..4 active bars.
  const activeBars = score >= 3.2 ? 4 : score >= 1.8 ? 3 : score >= 0.7 ? 2 : score > 0 ? 1 : 0;
  const barHeights = [5, 8, 11, 14];
  const activeColor =
    activeBars >= 3 ? "var(--text-primary)" : activeBars === 2 ? "var(--text-secondary)" : "var(--text-muted)";

  return (
    <span style={{ display: "inline-flex", alignItems: "flex-end", gap: "2px", height: "14px" }} aria-hidden="true">
      {barHeights.map((h, i) => (
        <span
          key={i}
          style={{
            width: "2.5px",
            height: `${h}px`,
            borderRadius: "1px",
            background: i < activeBars ? activeColor : "var(--border)",
          }}
        />
      ))}
    </span>
  );
}

export function SignalLedger({
  repos,
  stage,
  hoveredRepoId,
  focusedIndex,
  selectedRepoId,
  compareIds,
  page,
  totalPages,
  pageOffset,
  totalCount,
  onPageChange,
  onHoverRepo,
  onFocusIndex,
  onOpenDossier,
  onToggleCompare,
  onClearCompare,
}: SignalLedgerProps) {
  const [signalTooltipId, setSignalTooltipId] = useState<string | null>(null);

  const TH_STYLE: React.CSSProperties = {
    fontFamily: "var(--font-mono)",
    fontSize: "10px",
    letterSpacing: "0.06em",
    textTransform: "uppercase",
    color: "var(--text-muted)",
    fontWeight: 500,
    padding: "10px 16px",
    borderBottom: "1px solid var(--border)",
    whiteSpace: "nowrap",
    textAlign: "left",
  };

  return (
    <>
      <div className="panel" style={{ overflow: "visible" }}>
        <div style={{ width: "100%", overflowX: "auto" }}>
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              tableLayout: "fixed",
            }}
          >
            <colgroup>
              <col style={{ width: "42%" }} />
              <col style={{ width: "10%" }} />
              <col style={{ width: "13%" }} />
              <col style={{ width: "13%" }} />
              <col style={{ width: "22%" }} />
            </colgroup>
            <thead>
              <tr>
                <th style={TH_STYLE}>Repository</th>
                <th style={TH_STYLE}>7D Trend</th>
                <th style={{ ...TH_STYLE, textAlign: "right" }}>Scale / Vel</th>
                <th style={{ ...TH_STYLE, textAlign: "right" }}>Breakout Signal</th>
                <th style={{ ...TH_STYLE, textAlign: "right" }}>Health &amp; Age</th>
              </tr>
            </thead>
            <tbody>
              {repos.map((repo, idx) => {
                const isHovered = hoveredRepoId === repo.repo_id;
                const isFocused = focusedIndex === idx;
                const isSelected = selectedRepoId === repo.repo_id;
                const slug = `${repo.owner}/${repo.name}`;
                const isCompared = compareIds.includes(slug);
                const compareDisabled = !isCompared && compareIds.length >= 4;
                const breakoutVal = repo.breakout_score ?? repo.trend_score ?? 0;
                const accel = repo.acceleration ?? 0;
                const showActions = isHovered || isFocused || isSelected || isCompared;
                const stageBadge = stage === "all" ? getSignalStageBadge(repo) : null;

                return (
                  <tr
                    key={repo.repo_id}
                    data-radar-row-index={idx}
                    onMouseEnter={() => {
                      onHoverRepo(repo.repo_id);
                      onFocusIndex(idx);
                    }}
                    onMouseLeave={() => {
                      onHoverRepo(null);
                      if (signalTooltipId === repo.repo_id) setSignalTooltipId(null);
                    }}
                    onClick={() => {
                      onFocusIndex(idx);
                      onOpenDossier(repo);
                    }}
                    style={{
                      borderBottom: idx === repos.length - 1 ? "none" : "1px solid var(--border)",
                      background: isSelected
                        ? "rgba(255, 255, 255, 0.045)"
                        : isHovered || isFocused
                          ? "var(--bg-elevated)"
                          : "transparent",
                      boxShadow: isFocused && !isSelected ? "inset 2px 0 0 var(--text-muted)" : isSelected ? "inset 2px 0 0 var(--text-primary)" : "none",
                      cursor: "pointer",
                      transition: "background 0.1s ease",
                    }}
                  >
                    {/* 1. Rank & Repository */}
                    <td style={{ padding: "14px 16px", verticalAlign: "middle" }}>
                      <div style={{ display: "flex", alignItems: "flex-start", gap: "12px", minWidth: 0 }}>
                        <span
                          style={{
                            fontFamily: "var(--font-mono)",
                            fontSize: "11px",
                            color: "var(--text-muted)",
                            fontVariantNumeric: "tabular-nums",
                            paddingTop: "2px",
                            width: "20px",
                            flexShrink: 0,
                          }}
                        >
                          {String(pageOffset + idx + 1).padStart(2, "0")}
                        </span>

                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                            <span
                              style={{
                                fontFamily: "var(--font-mono)",
                                fontSize: "13px",
                                lineHeight: 1.3,
                                overflow: "hidden",
                                textOverflow: "ellipsis",
                                whiteSpace: "nowrap",
                                maxWidth: "100%",
                              }}
                            >
                              <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>{repo.owner}/</span>
                              <span style={{ color: "var(--text-primary)", fontWeight: 600 }}>{repo.name}</span>
                            </span>

                            <span
                              style={{
                                fontSize: "11px",
                                color: "var(--text-secondary)",
                                background: "var(--bg-primary)",
                                border: "1px solid var(--border)",
                                borderRadius: "4px",
                                padding: "1px 6px",
                                whiteSpace: "nowrap",
                                lineHeight: 1.4,
                              }}
                            >
                              {formatVerticalLabel(repo.category)}
                            </span>

                            {repo.primary_language && (
                              <span
                                style={{
                                  display: "inline-flex",
                                  alignItems: "center",
                                  gap: "5px",
                                  fontSize: "11px",
                                  color: "var(--text-muted)",
                                  whiteSpace: "nowrap",
                                }}
                              >
                                <span
                                  style={{
                                    width: "6px",
                                    height: "6px",
                                    borderRadius: "50%",
                                    background: getLanguageDotColor(repo.primary_language),
                                    flexShrink: 0,
                                  }}
                                />
                                {repo.primary_language}
                              </span>
                            )}

                            {stageBadge && (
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
                                  padding: "0 5px",
                                  lineHeight: 1.5,
                                  whiteSpace: "nowrap",
                                }}
                              >
                                {stageBadge}
                              </span>
                            )}
                          </div>

                          <div
                            style={{
                              fontSize: "12px",
                              color: "var(--text-muted)",
                              marginTop: "3px",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              whiteSpace: "nowrap",
                              lineHeight: 1.4,
                            }}
                          >
                            {repo.description?.trim() || "No repository description available."}
                          </div>
                        </div>
                      </div>
                    </td>

                    {/* 2. 7D Trend Sparkline */}
                    <td style={{ padding: "14px 16px", verticalAlign: "middle" }}>
                      <Sparkline data={repo.sparkline} id={repo.repo_id} />
                    </td>

                    {/* 3. Scale & Velocity */}
                    <td
                      style={{
                        padding: "14px 16px",
                        verticalAlign: "middle",
                        textAlign: "right",
                        fontFamily: "var(--font-mono)",
                        fontVariantNumeric: "tabular-nums",
                      }}
                    >
                      <div
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: "6px",
                          fontSize: "13px",
                          fontWeight: 600,
                          color: "#f4f4f5",
                          lineHeight: 1.35,
                        }}
                      >
                        <span>{formatVelocity(repo.vel ?? repo.star_velocity_7d)}</span>
                        {repo.is_spike && (
                          <span
                            title="One-day jump. Not yet sustained."
                            style={{
                              fontSize: "10px",
                              fontWeight: 500,
                              padding: "1px 5px",
                              borderRadius: "4px",
                              border: "1px solid var(--border)",
                              color: "var(--text-muted)",
                              background: "var(--bg-surface)",
                            }}
                          >
                            Spike
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: "11px", color: "var(--text-muted)", marginTop: "2px", lineHeight: 1.35 }}>
                        {formatCompactStars(repo.stars)} ★
                      </div>
                    </td>

                    {/* 4. Breakout Signal + Hover Breakdown Tooltip */}
                    <td
                      style={{
                        padding: "14px 16px",
                        verticalAlign: "middle",
                        textAlign: "right",
                        position: "relative",
                      }}
                      onMouseEnter={() => setSignalTooltipId(repo.repo_id)}
                      onMouseLeave={() => setSignalTooltipId(null)}
                    >
                      <div
                        style={{
                          display: "inline-flex",
                          flexDirection: "column",
                          alignItems: "flex-end",
                          gap: "5px",
                          fontFamily: "var(--font-mono)",
                          fontVariantNumeric: "tabular-nums",
                          width: "76px",
                        }}
                      >
                        <span style={{ fontSize: "13px", fontWeight: 600, color: "var(--text-primary)", lineHeight: 1.2 }}>
                          {repo.breakout_score_normalized ?? repo.breakout_percentile ?? Math.round(Math.min(100, (breakoutVal / 4.5) * 100))}
                        </span>
                        <div
                          style={{
                            width: "100%",
                            height: "2px",
                            background: "var(--border)",
                            borderRadius: "1px",
                            overflow: "hidden",
                          }}
                        >
                          <div
                            style={{
                              width: `${Math.max(0, Math.min(100, repo.breakout_percentile ?? (breakoutVal / 4.5) * 100))}%`,
                              height: "100%",
                              background: "#f4f4f5",
                            }}
                          />
                        </div>
                      </div>

                      {signalTooltipId === repo.repo_id && (
                        <div
                          onClick={(e) => e.stopPropagation()}
                          style={{
                            position: "absolute",
                            right: "16px",
                            ...(idx < 2 ? { top: "calc(100% - 4px)" } : { bottom: "calc(100% - 4px)" }),
                            width: "256px",
                            background: "var(--bg-primary)",
                            border: "1px solid var(--border)",
                            borderRadius: "6px",
                            padding: "10px 12px",
                            textAlign: "left",
                            zIndex: 45,
                            pointerEvents: "none",
                            display: "flex",
                            flexDirection: "column",
                            gap: "7px",
                          }}
                        >
                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "baseline",
                              fontFamily: "var(--font-mono)",
                              fontSize: "11px",
                              fontVariantNumeric: "tabular-nums",
                            }}
                          >
                            <span style={{ color: "var(--text-secondary)" }}>Breakout</span>
                            <span style={{ color: "var(--text-primary)", fontWeight: 600 }}>
                              {breakoutVal.toFixed(2)}
                            </span>
                          </div>
                          <div style={{ fontSize: "10.5px", color: "var(--text-muted)", lineHeight: 1.35, marginTop: "-4px" }}>
                            Composite momentum across acceleration, velocity inflection, and consistency.
                          </div>

                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "baseline",
                              fontFamily: "var(--font-mono)",
                              fontSize: "11px",
                              fontVariantNumeric: "tabular-nums",
                              borderTop: "1px solid var(--border)",
                              paddingTop: "6px",
                            }}
                          >
                            <span style={{ color: "var(--text-secondary)" }}>Trend</span>
                            <span style={{ color: "var(--text-primary)", fontWeight: 600 }}>
                              {(repo.trend_score ?? 0).toFixed(2)}
                            </span>
                          </div>
                          <div style={{ fontSize: "10.5px", color: "var(--text-muted)", lineHeight: 1.35, marginTop: "-4px" }}>
                            Age-damped 0–1 score combining star, commit, PR, and fork activity.
                          </div>

                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "baseline",
                              fontFamily: "var(--font-mono)",
                              fontSize: "11px",
                              fontVariantNumeric: "tabular-nums",
                              borderTop: "1px solid var(--border)",
                              paddingTop: "6px",
                            }}
                          >
                            <span style={{ color: "var(--text-secondary)" }}>Acceleration</span>
                            <span
                              style={{
                                color: accel > 0 ? "var(--accent-green)" : accel < 0 ? "var(--accent-red)" : "var(--text-muted)",
                                fontWeight: 600,
                              }}
                            >
                              {accel > 0 ? "+" : ""}
                              {accel.toFixed(2)}
                            </span>
                          </div>
                          <div style={{ fontSize: "10.5px", color: "var(--text-muted)", lineHeight: 1.35, marginTop: "-4px" }}>
                            7-day daily velocity minus prior 7-day daily velocity.
                          </div>
                        </div>
                      )}
                    </td>

                    {/* 5. Health & Age + Fixed-Width Hover Actions */}
                    <td style={{ padding: "14px 16px 14px 12px", verticalAlign: "middle", textAlign: "right" }}>
                      <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: "10px" }}>
                        <div
                          onClick={(e) => e.stopPropagation()}
                          className={`radar-row-actions${showActions ? " is-visible" : ""}`}
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            justifyContent: "flex-end",
                            gap: "4px",
                            width: "132px",
                            flexShrink: 0,
                          }}
                        >
                          <button
                            type="button"
                            onClick={() => onOpenDossier(repo)}
                            title="Peek dossier"
                            style={{
                              fontSize: "11px",
                              fontFamily: "var(--font-sans)",
                              color: "var(--text-secondary)",
                              background: "var(--bg-primary)",
                              border: "1px solid var(--border)",
                              borderRadius: "4px",
                              padding: "1px 6px",
                              cursor: "pointer",
                              lineHeight: 1.5,
                            }}
                          >
                            Peek
                          </button>
                          <button
                            type="button"
                            disabled={compareDisabled}
                            onClick={() => onToggleCompare(repo)}
                            title={compareDisabled ? "Maximum 4 repos for compare" : "Toggle compare"}
                            style={{
                              fontSize: "11px",
                              fontFamily: "var(--font-sans)",
                              color: isCompared ? "var(--bg-primary)" : "var(--text-secondary)",
                              background: isCompared ? "var(--text-primary)" : "var(--bg-primary)",
                              border: `1px solid ${isCompared ? "var(--text-primary)" : "var(--border)"}`,
                              borderRadius: "4px",
                              padding: "1px 6px",
                              cursor: compareDisabled ? "not-allowed" : "pointer",
                              opacity: compareDisabled ? 0.45 : 1,
                              lineHeight: 1.5,
                            }}
                          >
                            {isCompared ? "✓" : "Compare"}
                          </button>
                          <a
                            href={repo.github_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            title="Open on GitHub"
                            style={{
                              fontSize: "11px",
                              fontFamily: "var(--font-mono)",
                              color: "var(--text-muted)",
                              background: "var(--bg-primary)",
                              border: "1px solid var(--border)",
                              borderRadius: "4px",
                              padding: "1px 7px",
                              textDecoration: "none",
                              lineHeight: 1.5,
                              flexShrink: 0,
                            }}
                          >
                            ↗
                          </a>
                        </div>

                        <div
                          title={
                            repo.sustainability_label === "GREEN"
                              ? "Healthy: sustainability_score >= 0.70 (contributor growth, issue close rate, release cadence, fork ratio)"
                              : repo.sustainability_label === "YELLOW"
                                ? "Caution: sustainability_score 0.40–0.69 (moderate maintenance signals)"
                                : "Critical: sustainability_score < 0.40 (low contributor/release or stale activity)"
                          }
                          style={{ display: "inline-flex", alignItems: "center", gap: "8px", flexShrink: 0 }}
                        >
                          <StatusDot label={repo.sustainability_label} size="sm" />
                          <span
                            style={{
                              fontFamily: "var(--font-mono)",
                              fontSize: "11px",
                              color: "var(--text-muted)",
                              fontVariantNumeric: "tabular-nums",
                              minWidth: "32px",
                              textAlign: "right",
                            }}
                          >
                            {formatRepoAge(repo.age_days)}
                          </span>
                        </div>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        {totalPages > 1 && (
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "12px 16px",
              borderTop: "1px solid var(--border)",
              fontFamily: "var(--font-mono)",
              fontSize: "12px",
              fontVariantNumeric: "tabular-nums",
            }}
          >
            <span style={{ color: "var(--text-muted)" }}>
              Showing {pageOffset + 1}–{Math.min(pageOffset + repos.length, totalCount)} of {totalCount}
            </span>
            <div style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => onPageChange(page - 1)}
                style={{
                  height: "28px",
                  padding: "0 10px",
                  borderRadius: "6px",
                  border: "1px solid var(--border)",
                  background: "var(--bg-primary)",
                  color: page <= 1 ? "var(--text-muted)" : "var(--text-secondary)",
                  fontFamily: "var(--font-sans)",
                  fontSize: "12px",
                  fontWeight: 500,
                  cursor: page <= 1 ? "not-allowed" : "pointer",
                  opacity: page <= 1 ? 0.45 : 1,
                }}
              >
                ← Previous
              </button>
              <span style={{ color: "var(--text-secondary)", fontSize: "11px" }}>
                Page {page} / {totalPages}
              </span>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => onPageChange(page + 1)}
                style={{
                  height: "28px",
                  padding: "0 10px",
                  borderRadius: "6px",
                  border: "1px solid var(--border)",
                  background: "var(--bg-primary)",
                  color: page >= totalPages ? "var(--text-muted)" : "var(--text-primary)",
                  fontFamily: "var(--font-sans)",
                  fontSize: "12px",
                  fontWeight: 500,
                  cursor: page >= totalPages ? "not-allowed" : "pointer",
                  opacity: page >= totalPages ? 0.45 : 1,
                }}
              >
                Next →
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Floating Compare Dock (appears cleanly when 2-4 repos selected) */}
      {compareIds.length >= 2 && compareIds.length <= 4 && (
        <div
          role="region"
          aria-label="Compare selected repositories"
          style={{
            position: "fixed",
            bottom: "38px",
            left: "50%",
            transform: "translateX(-50%)",
            zIndex: 60,
            background: "var(--bg-surface)",
            border: "1px solid var(--border)",
            borderRadius: "8px",
            padding: "8px 12px",
            display: "flex",
            alignItems: "center",
            gap: "12px",
          }}
        >
          <span
            style={{
              fontFamily: "var(--font-mono)",
              fontSize: "12px",
              color: "var(--text-secondary)",
              fontVariantNumeric: "tabular-nums",
              whiteSpace: "nowrap",
            }}
          >
            {compareIds.length} selected
          </span>
          <Link
            href={`/compare?ids=${encodeURIComponent(compareIds.join(","))}`}
            style={{
              height: "28px",
              padding: "0 12px",
              borderRadius: "6px",
              background: "var(--text-primary)",
              color: "var(--bg-primary)",
              fontSize: "12px",
              fontWeight: 600,
              fontFamily: "var(--font-sans)",
              textDecoration: "none",
              display: "inline-flex",
              alignItems: "center",
              whiteSpace: "nowrap",
            }}
          >
            Compare {compareIds.length} repos →
          </Link>
          <button
            type="button"
            onClick={onClearCompare}
            style={{
              height: "28px",
              padding: "0 8px",
              borderRadius: "6px",
              border: "1px solid var(--border)",
              background: "transparent",
              color: "var(--text-muted)",
              fontSize: "12px",
              fontFamily: "var(--font-sans)",
              cursor: "pointer",
              whiteSpace: "nowrap",
            }}
          >
            Clear
          </button>
        </div>
      )}

      <style>{`
        .radar-row-actions {
          opacity: 0;
          pointer-events: none;
          transition: opacity 0.12s ease;
        }
        .radar-row-actions.is-visible {
          opacity: 1;
          pointer-events: auto;
        }
        @media (hover: none) {
          .radar-row-actions {
            opacity: 1;
            pointer-events: auto;
          }
        }
      `}</style>
    </>
  );
}
