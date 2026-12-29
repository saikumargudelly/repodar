"use client";

import React from "react";

export function HealthBadge({ label }: { label: string | null }) {
  if (!label) return null;
  const norm = label.toUpperCase().trim();
  let text = "Caution";
  let symbol = "▲";
  let color = "var(--accent-yellow)";
  let bg = "rgba(210, 153, 34, 0.1)";
  let borderRgb = "210, 153, 34";

  if (norm === "GREEN" || norm === "HEALTHY") {
    text = "Healthy";
    symbol = "✓";
    color = "var(--accent-green)";
    bg = "rgba(63, 185, 80, 0.08)";
    borderRgb = "63, 185, 80";
  } else if (norm === "RED" || norm === "CRITICAL" || norm === "LOW") {
    text = "Critical";
    symbol = "✕";
    color = "var(--accent-red)";
    bg = "rgba(248, 81, 73, 0.08)";
    borderRgb = "248, 81, 73";
  }

  return (
    <span style={{
      fontFamily: "var(--font-sans)",
      fontSize: "12px",
      fontWeight: 500,
      color,
      backgroundColor: bg,
      border: `1px solid rgba(${borderRgb}, 0.28)`,
      padding: "2px 8px",
      borderRadius: "4px",
      letterSpacing: "0.02em",
      display: "inline-flex",
      alignItems: "center",
      gap: "4px"
    }}>
      <span aria-hidden="true" style={{ fontSize: "12px", lineHeight: 1 }}>{symbol}</span>
      {text}
    </span>
  );
}
