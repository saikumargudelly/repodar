"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export function StatusBar() {
  const { data: overview } = useQuery({
    queryKey: ["overview"],
    queryFn: () => api.getOverview(),
    staleTime: 5 * 60 * 1000,
  });

  const alertCount = useQuery({
    queryKey: ["alerts"],
    queryFn: () => api.getAlerts(false, 20),
    staleTime: 60_000,
  });

  const unread = alertCount.data?.filter((a) => !a.is_read).length ?? 0;

  return (
    <div className="status-bar-cyber">
      <span style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
        <span
          aria-hidden="true"
          style={{
            width: "7px",
            height: "7px",
            borderRadius: "50%",
            background: "var(--accent-green, #3fb950)",
            boxShadow: "0 0 6px var(--accent-green, #3fb950)",
            display: "inline-block",
          }}
        />
        LIVE
      </span>
      <span className="sep">|</span>
      <span>{overview?.total_repos ?? "—"} REPOS</span>
      <span className="sep col-hide-mobile">|</span>
      <span className="col-hide-mobile">AI/ML ECOSYSTEM</span>
      {unread > 0 && (
        <>
          <span className="sep">|</span>
          <span>{unread} ALERTS</span>
        </>
      )}
      <span className="sep col-hide-tablet">|</span>
      <span className="col-hide-tablet">REPODAR v2.0 — GITHUB AI RADAR</span>
    </div>
  );
}
