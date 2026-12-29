"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useUnreadAlerts } from "@/lib/useUnreadAlerts";

export function StatusBar() {
  const { data: overview, isError } = useQuery({
    queryKey: ["overview"],
    queryFn: () => api.getOverview(),
    staleTime: 5 * 60 * 1000,
  });

  const { unreadCount: unread } = useUnreadAlerts();
  const statusColor = isError
    ? "var(--accent-red, #f85149)"
    : overview
      ? "var(--accent-green, #3fb950)"
      : "var(--text-muted, #8b949e)";
  const statusLabel = isError ? "OFFLINE" : overview ? "LIVE" : "CONNECTING";
  const repoCountLabel = overview?.total_repos != null
    ? overview.total_repos.toLocaleString("en-US")
    : "—";

  return (
    <div className="status-bar-cyber">
      <span style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
        <span
          aria-hidden="true"
          style={{
            width: "6px",
            height: "6px",
            borderRadius: "50%",
            background: statusColor,
            display: "inline-block",
          }}
        />
        {statusLabel}
      </span>
      <span className="sep">|</span>
      <span style={{ fontVariantNumeric: "tabular-nums" }}>{repoCountLabel} REPOS</span>
      <span className="sep col-hide-mobile">|</span>
      <span className="col-hide-mobile">AI/ML ECOSYSTEM</span>
      {unread > 0 && (
        <>
          <span className="sep">|</span>
          <span style={{ fontVariantNumeric: "tabular-nums" }}>{unread} ALERTS</span>
        </>
      )}
      <span className="sep col-hide-tablet">|</span>
      <span className="col-hide-tablet">REPODAR v2.0 — GITHUB AI RADAR</span>
    </div>
  );
}
