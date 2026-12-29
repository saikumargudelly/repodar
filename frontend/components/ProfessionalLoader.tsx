import React from "react";

interface ProfessionalLoaderProps {
  size?: number;
  text?: string;
}

export function ProfessionalLoader({ size = 50, text }: ProfessionalLoaderProps) {
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: "16px" }}>
      <div style={{ position: "relative", width: `${size}px`, height: `${size}px` }}>
        {/* Outer Ring */}
        <div style={{
          position: "absolute",
          inset: 0,
          borderRadius: "50%",
          borderWidth: "2px",
          borderStyle: "solid",
          borderRightColor: "var(--border)",
          borderBottomColor: "var(--border)",
          borderLeftColor: "var(--border)",
          borderTopColor: "var(--text-primary)",
          animation: "rotate-cw 1.2s linear infinite",
        }} />
        {/* Inner Ring */}
        <div style={{
          position: "absolute",
          inset: "8px",
          borderRadius: "50%",
          borderWidth: "2px",
          borderStyle: "solid",
          borderTopColor: "transparent",
          borderRightColor: "transparent",
          borderLeftColor: "transparent",
          borderBottomColor: "var(--accent-yellow, #d29922)",
          animation: "rotate-ccw 0.9s linear infinite",
        }} />
      </div>
      {text && (
        <p style={{
          margin: 0,
          fontFamily: "var(--font-mono, monospace)",
          fontSize: "12px",
          fontWeight: 500,
          letterSpacing: "0.1em",
          color: "var(--color-text-secondary, #8b949e)",
          textTransform: "uppercase",
        }}>
          {text}
        </p>
      )}
    </div>
  );
}
