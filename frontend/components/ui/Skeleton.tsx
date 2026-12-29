/**
 * Skeleton — unified shimmer loading component for Repodar.
 *
 * Replaces: DashboardSkeleton, TableSkeleton, ProfessionalLoader
 *
 * Usage:
 *   <Skeleton shape="kpi" />               — 4 KPI card shimmers
 *   <Skeleton shape="table" rows={8} />    — table header + N shimmer rows
 *   <Skeleton shape="chart" height={220} />— chart area shimmer
 *   <Skeleton shape="text" lines={3} />    — paragraph text shimmer
 *   <Skeleton shape="page" />              — full overview page skeleton
 */

import React from "react";

// ── Primitive: a single shimmer block ────────────────────────────────────────

interface ShimmerBoxProps {
  width?: string | number;
  height?: string | number;
  borderRadius?: string | number;
  style?: React.CSSProperties;
}

export function ShimmerBox({ width = "100%", height = 16, borderRadius = 6, style }: ShimmerBoxProps) {
  return (
    <div
      className="skeleton-box"
      style={{
        width,
        height,
        borderRadius,
        flexShrink: 0,
        ...style,
      }}
    />
  );
}

// ── Shape variants ────────────────────────────────────────────────────────────

function KpiSkeleton() {
  return (
    <div className="stat-grid" style={{ gap: "12px" }}>
      {Array.from({ length: 4 }).map((_, i) => (
        <div
          key={i}
          style={{
            border: "1px solid var(--border)",
            borderRadius: "var(--card-radius)",
            padding: "16px",
            display: "flex",
            flexDirection: "column",
            gap: "8px",
            background: "var(--bg-surface)",
            minWidth: 0,
          }}
        >
          <ShimmerBox width="55%" height={12} />
          <ShimmerBox width="45%" height={28} />
          <ShimmerBox width="70%" height={12} />
        </div>
      ))}
    </div>
  );
}

function TableSkeleton({ rows = 8 }: { rows?: number }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", width: "100%", overflow: "hidden" }}>
      {/* Header row */}
      <div className="skeleton-table-row" style={{ padding: "8px 16px" }}>
        <ShimmerBox width={24} height={12} />
        <ShimmerBox width="35%" height={12} />
        <ShimmerBox width="14%" height={12} style={{ marginLeft: "auto" }} />
        <div className="skeleton-hide-mobile" style={{ width: "12%" }}>
          <ShimmerBox width="100%" height={12} />
        </div>
        <div className="skeleton-hide-mobile" style={{ width: 52 }}>
          <ShimmerBox width="100%" height={12} />
        </div>
      </div>
      {/* Data rows */}
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          className="skeleton-table-row"
          style={{ opacity: Math.max(0.35, 1 - i * 0.08) }}
        >
          <ShimmerBox width={24} height={12} />
          <div style={{ flex: 2, minWidth: 0, display: "flex", flexDirection: "column", gap: "4px" }}>
            <ShimmerBox width="65%" height={12} />
            <ShimmerBox width="40%" height={12} />
          </div>
          <ShimmerBox width="14%" height={12} style={{ marginLeft: "auto" }} />
          <div className="skeleton-hide-mobile" style={{ width: "12%" }}>
            <ShimmerBox width="100%" height={12} />
          </div>
          <div className="skeleton-hide-mobile" style={{ width: 52 }}>
            <ShimmerBox width="100%" height={20} borderRadius={4} />
          </div>
        </div>
      ))}
    </div>
  );
}

function ChartSkeleton({ height = 220 }: { height?: number }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "12px", width: "100%", minWidth: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: "12px" }}>
        <ShimmerBox width="30%" height={12} />
        <ShimmerBox width="14%" height={12} />
      </div>
      <ShimmerBox width="100%" height={height} borderRadius={8} />
    </div>
  );
}

function TextSkeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px", width: "100%" }}>
      {Array.from({ length: lines }).map((_, i) => (
        <ShimmerBox
          key={i}
          width={i === lines - 1 ? "60%" : "100%"}
          height={12}
        />
      ))}
    </div>
  );
}

/** Full overview-page skeleton: responsive across desktop, tablet, and phone. */
function PageSkeleton() {
  return (
    <div className="page-root" style={{ display: "flex", flexDirection: "column", gap: "24px" }}>
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
          <ShimmerBox width={112} height={12} />
          <ShimmerBox width={192} height={24} />
        </div>
        <ShimmerBox width={120} height={32} borderRadius={8} />
      </div>
      {/* KPIs */}
      <KpiSkeleton />
      {/* Chart area */}
      <div className="skeleton-page-grid">
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            gap: "12px",
            border: "1px solid var(--border)",
            borderRadius: "var(--card-radius)",
            padding: "16px",
            background: "var(--bg-surface)",
            minWidth: 0,
          }}
        >
          <ShimmerBox width="60%" height={12} />
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} style={{ display: "flex", alignItems: "center", gap: "12px" }}>
              <ShimmerBox width={24} height={12} />
              <ShimmerBox width="55%" height={12} />
              <ShimmerBox width={40} height={12} style={{ marginLeft: "auto" }} />
            </div>
          ))}
        </div>
        <div
          style={{
            border: "1px solid var(--border)",
            borderRadius: "var(--card-radius)",
            padding: "16px",
            background: "var(--bg-surface)",
            minWidth: 0,
          }}
        >
          <ChartSkeleton height={280} />
        </div>
      </div>
    </div>
  );
}

// ── Main export ───────────────────────────────────────────────────────────────

export type SkeletonShape = "kpi" | "table" | "chart" | "text" | "page";

export interface SkeletonProps {
  shape: SkeletonShape;
  /** Number of rows (table shape only) */
  rows?: number;
  /** Chart height in px (chart shape only) */
  height?: number;
  /** Number of text lines (text shape only) */
  lines?: number;
}

export function Skeleton({ shape, rows = 8, height = 220, lines = 3 }: SkeletonProps) {
  switch (shape) {
    case "kpi":   return <KpiSkeleton />;
    case "table": return <TableSkeleton rows={rows} />;
    case "chart": return <ChartSkeleton height={height} />;
    case "text":  return <TextSkeleton lines={lines} />;
    case "page":  return <PageSkeleton />;
    default:      return null;
  }
}
