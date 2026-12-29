"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import { hierarchy, treemap, treemapSquarify } from "d3-hierarchy";
import type { RadarRepo } from "@/lib/api";
import {
  formatStars,
  formatVelocity,
  getAccentColor,
  getCanonicalCategory,
  getDailyVelocity,
  getHealthStatus,
  getRadarScore,
  getTileTone,
  getTrendSeries,
  isEarlyGem,
} from "@/lib/radarAdapter";

interface MomentumMapProps {
  repos: RadarRepo[];
  selectedId: string | null;
  onSelect: (repo: RadarRepo) => void;
  isLoading?: boolean;
}

interface TreeNodeData {
  name: string;
  weight?: number;
  repo?: RadarRepo;
  totalVel?: number;
  children?: TreeNodeData[];
}

interface TooltipState {
  repo: RadarRepo;
  x: number;
  y: number;
}

const CLUSTER_HEADER_H = 22;
const MAX_TREEMAP_REPOS = 45;

export function MomentumMap({
  repos,
  selectedId,
  onSelect,
  isLoading,
}: MomentumMapProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [tooltip, setTooltip] = useState<TooltipState | null>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;

    const update = () => {
      const rect = el.getBoundingClientRect();
      setSize((prev) =>
        Math.abs(prev.w - rect.width) < 1 && Math.abs(prev.h - rect.height) < 1
          ? prev
          : { w: rect.width, h: rect.height }
      );
    };

    update();
    const observer = new ResizeObserver(update);
    observer.observe(el);
    return () => observer.disconnect();
  }, [isLoading]);

  const mapRepos = useMemo(() => {
    const seen = new Set<string>();
    const deduped: RadarRepo[] = [];
    for (const r of [...repos].sort((a, b) => getDailyVelocity(b) - getDailyVelocity(a))) {
      const key = `${r.owner}/${r.name}`.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      deduped.push(r);
    }
    return deduped.length <= MAX_TREEMAP_REPOS ? deduped : deduped.slice(0, MAX_TREEMAP_REPOS);
  }, [repos]);

  const { minVel, maxVel } = useMemo(() => {
    if (mapRepos.length === 0) return { minVel: 0, maxVel: 0 };
    let min = Infinity;
    let max = -Infinity;
    for (const r of mapRepos) {
      const v = getDailyVelocity(r);
      if (v < min) min = v;
      if (v > max) max = v;
    }
    return { minVel: min, maxVel: max };
  }, [mapRepos]);

  const clusters = useMemo(() => {
    if (size.w < 40 || size.h < 40 || mapRepos.length === 0) return [];

    const byCat = new Map<string, RadarRepo[]>();
    for (const r of mapRepos) {
      const cat = getCanonicalCategory(r);
      const list = byCat.get(cat);
      if (list) list.push(r);
      else byCat.set(cat, [r]);
    }

    const catNodes: TreeNodeData[] = Array.from(byCat.entries()).map(([cat, items]) => {
      const sortedItems = [...items].sort(
        (a, b) => getDailyVelocity(b) - getDailyVelocity(a)
      );
      return {
        name: cat,
        totalVel: sortedItems.reduce((s, x) => s + getDailyVelocity(x), 0),
        children: sortedItems.map((r) => ({
          name: r.repo_id,
          repo: r,
          weight: Math.pow(Math.max(1, getDailyVelocity(r)), 0.7),
        })),
      };
    });

    const rootHierarchy = hierarchy<TreeNodeData>({
      name: "root",
      children: catNodes,
    })
      .sum((d) => d.weight ?? 0)
      .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));

    const layout = treemap<TreeNodeData>()
      .tile(treemapSquarify)
      .size([size.w, size.h])
      .paddingTop((node) => (node.depth === 1 ? CLUSTER_HEADER_H + 3 : 0))
      .paddingRight((node) => (node.depth === 1 ? 3 : 0))
      .paddingBottom((node) => (node.depth === 1 ? 3 : 0))
      .paddingLeft((node) => (node.depth === 1 ? 3 : 0))
      .paddingInner(2)
      .round(false);

    const laidOut = layout(rootHierarchy);
    return laidOut.children ?? [];
  }, [mapRepos, size.w, size.h]);

  const clampTooltip = (clientX: number, clientY: number) => {
    const winW = typeof window !== "undefined" ? window.innerWidth : 1200;
    const winH = typeof window !== "undefined" ? window.innerHeight : 800;
    const x = clientX + 14 + 240 > winW ? Math.max(8, clientX - 245) : clientX + 14;
    const y = clientY + 14 + 115 > winH ? Math.max(8, clientY - 115) : clientY + 14;
    return { x, y };
  };

  if (isLoading) {
    return (
      <div
        className="radar-skeleton"
        style={{
          flex: 1,
          minHeight: "320px",
          background: "var(--rail)",
          padding: "10px",
          display: "grid",
          gridTemplateColumns: "2fr 1fr",
          gap: "8px",
        }}
      >
        <div className="radar-skeleton" style={{ height: "100%" }} />
        <div style={{ display: "grid", gridTemplateRows: "1fr 1fr", gap: "8px" }}>
          <div className="radar-skeleton" style={{ height: "100%" }} />
          <div className="radar-skeleton" style={{ height: "100%" }} />
        </div>
      </div>
    );
  }

  return (
    <div
      ref={wrapRef}
      style={{
        flex: 1,
        position: "relative",
        background: "var(--rail)",
        border: "1px solid var(--border)",
        borderRadius: "10px",
        overflow: "hidden",
        minHeight: "320px",
      }}
    >
      {clusters.map((cluster) => {
        const cw = Math.max(0, cluster.x1 - cluster.x0);
        const ch = Math.max(0, cluster.y1 - cluster.y0);
        const totalVel = cluster.data.totalVel ?? 0;

        return (
          <div
            key={cluster.data.name}
            style={{
              position: "absolute",
              left: `${cluster.x0}px`,
              top: `${cluster.y0}px`,
              width: `${cw}px`,
              height: `${ch}px`,
              border: "1px solid rgba(255,255,255,0.06)",
              background: "rgba(255,255,255,0.01)",
              overflow: "hidden",
            }}
          >
            <div
              className="mono"
              style={{
                height: `${CLUSTER_HEADER_H}px`,
                padding: "0 8px",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                fontSize: "12px",
                fontWeight: 600,
                letterSpacing: "0.6px",
                color: "var(--muted)",
                background: "rgba(255,255,255,0.025)",
                borderBottom: "1px solid rgba(255,255,255,0.05)",
              }}
            >
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                {cluster.data.name.toUpperCase()}
              </span>
              {cw > 110 && <span>{formatVelocity(totalVel)}</span>}
            </div>

            {(cluster.children ?? []).map((leaf) => {
              const r = leaf.data.repo;
              if (!r) return null;

              const lx = leaf.x0 - cluster.x0;
              const ly = leaf.y0 - cluster.y0;
              const lw = Math.max(0, leaf.x1 - leaf.x0);
              const lh = Math.max(0, leaf.y1 - leaf.y0);

              const col = getAccentColor(r);
              const early = isEarlyGem(r);
              const health = getHealthStatus(r);
              const tone = getTileTone(r, minVel, maxVel);
              const vel = getDailyVelocity(r);
              const score = getRadarScore(r);

              const showLarge = lw > 175 && lh > 105;
              const showMed = lw > 95 && lh > 52;
              const showMini = lw > 44 && lh > 24;

              const trend = showLarge ? getTrendSeries(r) : [];
              const maxT = showLarge ? Math.max(...trend, 1) : 1;
              const sparkPts = showLarge
                ? trend
                    .map(
                      (v, i) =>
                        `${(i / Math.max(1, trend.length - 1)) * 90},${26 - (v / maxT) * 22}`
                    )
                    .join(" ")
                : "";

              return (
                <div
                  key={r.repo_id}
                  className={`radar-tm-tile ${r.repo_id === selectedId ? "selected" : ""}`}
                  style={{
                    position: "absolute",
                    left: `${lx}px`,
                    top: `${ly}px`,
                    width: `${lw}px`,
                    height: `${lh}px`,
                    padding: "1px",
                    cursor: "pointer",
                  }}
                  onClick={() => onSelect(r)}
                  onMouseEnter={(e) => {
                    const pos = clampTooltip(e.clientX, e.clientY);
                    setTooltip({ repo: r, ...pos });
                  }}
                  onMouseMove={(e) => {
                    const pos = clampTooltip(e.clientX, e.clientY);
                    setTooltip({ repo: r, ...pos });
                  }}
                  onMouseLeave={() => setTooltip(null)}
                >
                  <div className={`radar-tm-inner ${tone}`}>
                    {showMini && (
                      <>
                        <div
                          style={{
                            display: "flex",
                            justifyContent: "space-between",
                            alignItems: "flex-start",
                            gap: "4px",
                          }}
                        >
                          <span
                            className="mono"
                            style={{
                              fontWeight: 700,
                              color: "#fff",
                              whiteSpace: "nowrap",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                              fontSize: showLarge ? "13px" : "11px",
                              display: "inline-flex",
                              alignItems: "center",
                              gap: "5px",
                              minWidth: 0,
                            }}
                          >
                            {health !== "Healthy" && (
                              <span
                                title={`${health} maintainer health`}
                                style={{
                                  width: "6px",
                                  height: "6px",
                                  borderRadius: "50%",
                                  background:
                                    health === "Critical" ? "#f85149" : "var(--amber)",
                                  flexShrink: 0,
                                }}
                              />
                            )}
                            <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>
                              {r.name}
                            </span>
                          </span>
                          {showLarge && (
                            <span
                              className="mono"
                              style={{
                                fontSize: "12px",
                                padding: "1px 5px",
                                borderRadius: "3px",
                                background: "rgba(0,0,0,0.35)",
                                border: "1px solid rgba(255,255,255,0.12)",
                                whiteSpace: "nowrap",
                                color: col,
                              }}
                            >
                              {early ? "GEM" : "BRK"}
                            </span>
                          )}
                        </div>

                        {showMed ? (
                          <div
                            style={{
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "flex-end",
                              gap: "6px",
                            }}
                          >
                            <div>
                              <div
                                className="mono"
                                style={{
                                  fontWeight: 700,
                                  color: col,
                                  fontSize: showLarge ? "16px" : "12.5px",
                                }}
                              >
                                {formatVelocity(vel)}
                              </div>
                              {showLarge && (
                                <div
                                  className="mono"
                                  style={{ fontSize: "12px", color: "rgba(255,255,255,0.65)" }}
                                >
                                  {formatStars(r.stars)}★ · Score {score}
                                </div>
                              )}
                            </div>
                            {showLarge && (
                              <svg
                                width="90"
                                height="28"
                                style={{ opacity: 0.9, flexShrink: 0 }}
                                aria-hidden="true"
                              >
                                <polyline
                                  fill="none"
                                  stroke={col}
                                  strokeWidth="1.8"
                                  points={sparkPts}
                                />
                              </svg>
                            )}
                          </div>
                        ) : (
                          <div
                            className="mono"
                            style={{ fontWeight: 700, color: col, fontSize: "12px" }}
                          >
                            {formatVelocity(vel)}
                          </div>
                        )}
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        );
      })}

      {tooltip && (
        <div
          style={{
            position: "fixed",
            left: `${tooltip.x}px`,
            top: `${tooltip.y}px`,
            pointerEvents: "none",
            background: "#161822",
            border: "1px solid var(--border-hi)",
            borderRadius: "8px",
            padding: "9px 11px",
            width: "235px",
            boxShadow: "0 16px 36px rgba(0,0,0,0.65)",
            zIndex: 60,
            fontSize: "12px",
          }}
        >
          <div className="mono" style={{ fontWeight: 700, marginBottom: "3px", color: "#fff" }}>
            {tooltip.repo.owner}/{tooltip.repo.name}
          </div>
          <div
            style={{
              color: "var(--muted)",
              fontSize: "12px",
              marginBottom: "6px",
              lineHeight: 1.35,
            }}
          >
            {tooltip.repo.description || "Accelerating 7-day GitHub momentum signal."}
          </div>
          <div
            className="mono"
            style={{
              display: "flex",
              justifyContent: "space-between",
              fontSize: "12px",
              borderTop: "1px solid var(--border)",
              paddingTop: "5px",
            }}
          >
            <span style={{ color: getAccentColor(tooltip.repo) }}>
              {formatVelocity(getDailyVelocity(tooltip.repo))}
            </span>
            <span>{formatStars(tooltip.repo.stars)}★</span>
            <span>Score {getRadarScore(tooltip.repo)}</span>
          </div>
        </div>
      )}
    </div>
  );
}
