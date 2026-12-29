"use client";

import Link from "next/link";
import { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { formatAsOfTimestamp } from "@/lib/formatters";
import { HealthBadge } from "@/components/repo/HealthBadge";
import Logo from "@/components/Logo";

interface UnifiedGridRow {
  repo_id: string;
  owner: string;
  name: string;
  category: string;
  language: string | null;
  metricLabel: string;
  metricValue: string;
  sustainabilityLabel: string;
}

export default function LandingPage() {
  const [mounted, setMounted] = useState(false);
  const [gridTab, setGridTab] = useState<"breakouts" | "gems" | "new">("breakouts");
  const [digestEmail, setDigestEmail] = useState("");
  const [subscribing, setSubscribing] = useState(false);
  const [subscribeFeedback, setSubscribeFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  const {
    data: snapshot,
    isLoading: snapshotLoading,
    isFetching: snapshotFetching,
    isError: snapshotError,
    refetch: refetchSnapshot,
  } = useQuery({
    queryKey: ["landing-public-snapshot"],
    queryFn: () => api.getPublicSnapshot(),
    staleTime: 5 * 60 * 1000,
    retry: 1,
  });

  const overview = snapshot?.overview ?? null;
  const weeklyReport = snapshot?.weeklyReport ?? null;
  const recentAlerts = snapshot?.alerts ?? null;
  const breakouts = snapshot?.leaderboard ?? null;
  const gems = snapshot?.earlyGems ?? null;
  const newRepos = snapshot?.earlyNew ?? null;

  const isWarmingUp = !snapshotLoading && (snapshotError || Boolean(snapshot?.warmingUp));
  const digestEnabled = snapshot?.digest_enabled === true;
  const overviewLoading = snapshotLoading;
  const overviewError = isWarmingUp;
  const reportLoading = snapshotLoading;
  const reportError = isWarmingUp;
  const alertsLoading = snapshotLoading;
  const alertsError = isWarmingUp;

  const getGridRows = (): UnifiedGridRow[] => {
    if (gridTab === "breakouts" && breakouts?.entries) {
      return breakouts.entries.map((entry) => ({
        repo_id: entry.repo_id,
        owner: entry.owner,
        name: entry.name,
        category: entry.category,
        language: entry.primary_language,
        metricLabel: "7D Delta",
        metricValue: `+${entry.star_gain.toLocaleString()}★`,
        sustainabilityLabel: entry.sustainability_label,
      }));
    }
    if (gridTab === "gems" && gems) {
      return gems.map((item) => ({
        repo_id: item.repo_id,
        owner: item.owner,
        name: item.name,
        category: item.category,
        language: item.primary_language,
        metricLabel: "Breakout Score",
        metricValue: (item.breakout_score ?? 0).toFixed(1),
        sustainabilityLabel: item.sustainability_label,
      }));
    }
    if (gridTab === "new" && newRepos) {
      return newRepos.map((item) => ({
        repo_id: item.repo_id,
        owner: item.owner,
        name: item.name,
        category: item.category,
        language: item.primary_language,
        metricLabel: "Novelty Score",
        metricValue: (item.novelty_score ?? 0).toFixed(2),
        sustainabilityLabel: item.sustainability_label,
      }));
    }
    return [];
  };

  const rows = getGridRows();
  const isGridLoading = snapshotLoading;
  const isGridError = isWarmingUp;

  const retrySnapshot = () => {
    void refetchSnapshot();
  };

  const handleSubscribe = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = digestEmail.trim();
    if (!trimmed) return;
    setSubscribing(true);
    setSubscribeFeedback(null);
    try {
      const res = await api.subscribe(trimmed);
      setSubscribeFeedback({ ok: true, text: res.message });
      if (!res.confirmed) setDigestEmail("");
    } catch (err) {
      setSubscribeFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Could not subscribe right now. Please try again.",
      });
    } finally {
      setSubscribing(false);
    }
  };

  const healthyRatio =
    overview && overview.total_repos > 0
      ? `${((overview.healthy_repos / overview.total_repos) * 100).toFixed(1)}%`
      : null;

  return (
    <div className="ld-page">
      <style>{`
        .ld-page {
          --bg-primary: #1e1d1c;
          --bg-surface: #262524;
          --bg-elevated: #2e2d2c;
          --border: #31302f;
          --text-primary: #e6edf3;
          --text-secondary: #bac3cc;
          --text-muted: #8b949e;
          --accent-yellow: #d29922;
          --accent-green: #3fb950;
          --accent-red: #f85149;
          --brand-grad: linear-gradient(135deg, #d29922 0%, #b07e15 100%);
          --font-sans: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;

          font-family: var(--font-sans);
          background-color: var(--bg-primary);
          color: var(--text-primary);
          min-height: 100vh;
          overflow-x: hidden;
          line-height: 1.5;
        }

        /* Nav */
        .ld-nav {
          position: fixed; top: 0; left: 0; right: 0; z-index: 100;
          height: 56px; display: flex; align-items: center; justify-content: space-between;
          padding: 0 2rem; background: rgba(30, 29, 28, 0.85);
          backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
          border-bottom: 1px solid var(--border);
        }
        @media (max-width: 640px) {
          .ld-nav { padding: 0 1rem; }
        }
        .ld-logo {
          display: flex; align-items: center; gap: 8px;
          text-decoration: none; color: var(--text-primary); font-weight: 700; font-size: 15px;
        }
        .ld-nav-right { display: flex; align-items: center; gap: 12px; }
        .ld-btn-ghost {
          color: var(--text-secondary); text-decoration: none; font-size: 12px; font-weight: 500;
          padding: 6px 12px; border-radius: 6px; transition: background 0.15s, color 0.15s;
          background: transparent; cursor: pointer;
        }
        .ld-btn-ghost:hover { background: var(--bg-surface); color: var(--text-primary); }
        .ld-btn-solid {
          background: var(--brand-grad); color: var(--bg-primary); text-decoration: none;
          font-size: 12px; font-weight: 600; padding: 7px 14px; border-radius: 6px;
          transition: transform 0.15s, opacity 0.15s; border: none; cursor: pointer;
        }
        .ld-btn-solid:hover {
          opacity: 0.95;
          transform: translateY(-0.5px);
        }

        /* Main Container */
        .ld-container {
          max-width: 1440px; margin: 0 auto; padding: 90px 2rem 60px;
        }
        @media (max-width: 640px) {
          .ld-container { padding: 80px 1rem 40px; }
        }

        /* Hero */
        .ld-hero { text-align: center; margin-bottom: 56px; position: relative; }
        .ld-badge {
          display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 500;
          color: var(--text-muted); background: var(--bg-surface); border: 1px solid var(--border);
          padding: 4px 12px; border-radius: 4px; margin-bottom: 16px; text-transform: uppercase;
          letter-spacing: 0.04em;
        }
        .ld-badge-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--accent-green); }
        .ld-h1 {
          font-size: 44px; font-weight: 700; line-height: 1.15; letter-spacing: -0.02em;
          margin: 0 auto 16px; color: #ffffff; max-width: 880px; text-wrap: balance;
        }
        .ld-h1 em { font-style: normal; color: var(--accent-yellow); }
        @media (max-width: 768px) {
          .ld-h1 { font-size: 30px; }
        }
        .ld-desc {
          font-size: 15px; color: var(--text-secondary); max-width: 620px; margin: 0 auto 28px;
          line-height: 1.6;
        }
        .ld-hero-ctas { display: flex; justify-content: center; gap: 12px; flex-wrap: wrap; }
        .ld-hero-ctas .ld-btn-ghost {
          border: 1px solid var(--border);
        }
        .ld-hero-ctas .ld-btn-ghost:hover {
          background: var(--bg-surface);
        }

        /* Side-by-Side Product Sections */
        .ld-preview-section {
          display: grid;
          grid-template-columns: 1.1fr 0.9fr;
          gap: 28px;
          margin-bottom: 56px;
        }
        @media (max-width: 1024px) {
          .ld-preview-section {
            grid-template-columns: 1fr;
          }
        }

        /* Left Side: Dynamic Grid Panel */
        .ld-grid-panel {
          display: flex;
          flex-direction: column;
          text-align: left;
        }
        .ld-grid-title {
          font-size: 18px; font-weight: 700; color: #ffffff; margin-bottom: 6px;
          letter-spacing: -0.01em;
        }
        .ld-grid-subtitle {
          font-size: 12px; color: var(--text-muted); margin-bottom: 16px;
        }
        .ld-tabs {
          display: inline-flex; background: var(--bg-surface); padding: 3px;
          border-radius: 8px; border: 1px solid var(--border); margin-bottom: 14px;
          align-self: flex-start;
        }
        .ld-tab {
          background: transparent; border: none; color: var(--text-secondary);
          font-size: 12px; font-weight: 600; padding: 6px 12px; border-radius: 6px;
          cursor: pointer; transition: all 0.15s;
        }
        .ld-tab:hover { color: #ffffff; }
        .ld-tab.active {
          background: var(--bg-elevated); color: #ffffff;
          border: 1px solid rgba(255, 255, 255, 0.03);
        }

        /* Responsive Table */
        .ld-table-container {
          background: var(--bg-surface); border: 1px solid var(--border); border-radius: 10px;
          overflow-x: auto; width: 100%; box-shadow: 0 4px 20px rgba(0,0,0,0.15);
        }
        .ld-table { width: 100%; border-collapse: collapse; text-align: left; }
        .ld-th {
          padding: 12px 12px; font-size: 12px; font-weight: 500; color: var(--text-muted);
          border-bottom: 1px solid var(--border); text-transform: uppercase; letter-spacing: 0.03em;
        }
        .ld-tr { border-bottom: 1px solid var(--border); transition: background 0.1s; }
        .ld-tr:hover { background: rgba(255, 255, 255, 0.015); }
        .ld-tr:last-child { border-bottom: none; }
        .ld-td { padding: 12px 12px; font-size: 12px; color: var(--text-secondary); vertical-align: middle; font-variant-numeric: tabular-nums; }
        @media (max-width: 640px) {
          .ld-col-rank { display: none; }
          .ld-th, .ld-td { padding: 8px 8px; }
        }
        .ld-repo-link { font-weight: 600; color: #ffffff; text-decoration: none; transition: color 0.15s; }
        .ld-repo-link:hover { color: var(--accent-yellow); }

        /* Right Side: Live Overview Preview */
        .ld-preview-browser {
          background: var(--bg-surface);
          border: 1px solid var(--border);
          border-radius: 12px;
          overflow: hidden;
          box-shadow: 0 8px 30px rgba(0, 0, 0, 0.3);
          display: flex;
          flex-direction: column;
          text-align: left;
        }
        .ld-browser-header {
          background: var(--bg-elevated);
          padding: 10px 16px;
          border-bottom: 1px solid var(--border);
          display: flex;
          align-items: center;
          gap: 14px;
        }
        .ld-browser-dots { display: flex; gap: 6px; }
        .ld-browser-dot { width: 8px; height: 8px; border-radius: 50%; }
        .ld-browser-address {
          flex: 1;
          background: var(--bg-primary);
          border: 1px solid var(--border);
          border-radius: 6px;
          font-family: var(--font-mono);
          font-size: 12px;
          color: var(--text-muted);
          padding: 2px 10px;
          user-select: none;
          max-width: 240px;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .ld-browser-body {
          padding: 18px;
          display: flex;
          flex-direction: column;
          gap: 14px;
        }

        .ld-mock-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          border-bottom: 1px solid var(--border);
          padding-bottom: 10px;
        }
        .ld-mock-title { font-size: 13px; font-weight: 700; color: #ffffff; }
        .ld-mock-badge {
          background: rgba(63, 185, 80, 0.1);
          border: 1px solid rgba(63, 185, 80, 0.2);
          color: var(--accent-green);
          font-size: 12px;
          font-weight: 700;
          padding: 1px 6px;
          border-radius: 4px;
          text-transform: uppercase;
        }

        .ld-mock-stats {
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          gap: 10px;
        }
        .ld-mock-stat-card {
          background: var(--bg-elevated);
          border: 1px solid var(--border);
          border-radius: 6px;
          padding: 10px;
        }
        .ld-mock-stat-label {
          font-size: 12px; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.02em;
        }
        .ld-mock-stat-val {
          font-size: 14px; font-weight: 800; color: #ffffff; margin-top: 2px;
        }
        .ld-mock-stat-trend {
          font-size: 12px; color: var(--accent-green); font-weight: 600; margin-top: 1px;
        }

        .ld-mock-intel {
          background: rgba(210, 153, 34, 0.03);
          border: 1px solid rgba(210, 153, 34, 0.15);
          border-radius: 6px;
          padding: 12px;
        }
        .ld-mock-intel-title {
          font-size: 12px; font-weight: 700; color: var(--accent-yellow);
          text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 4px;
          display: flex; align-items: center; gap: 4px;
        }
        .ld-mock-intel-text {
          font-size: 12px; color: var(--text-secondary); line-height: 1.5;
        }

        .ld-mock-categories { display: flex; flex-direction: column; gap: 8px; }
        .ld-mock-cat-row {
          background: var(--bg-elevated);
          border: 1px solid var(--border);
          border-radius: 6px;
          padding: 8px 10px;
          display: flex;
          flex-direction: column;
          gap: 6px;
        }
        .ld-mock-cat-header { display: flex; justify-content: space-between; align-items: center; }
        .ld-mock-cat-name { font-size: 12px; font-weight: 700; color: #ffffff; }
        .ld-mock-cat-growth { font-size: 12px; font-weight: 600; color: var(--accent-green); }
        .ld-mock-progress-bg {
          height: 3px; background: var(--bg-primary); border-radius: 2px; overflow: hidden; width: 100%;
        }
        .ld-mock-progress-bar {
          height: 100%; background: var(--accent-yellow); border-radius: 2px;
        }

        .ld-mock-alerts {
          display: flex;
          flex-direction: column;
          gap: 6px;
          border-top: 1px solid var(--border);
          padding-top: 14px;
          margin-top: 6px;
        }
        .ld-mock-alert-row {
          display: flex;
          align-items: center;
          gap: 8px;
          background: rgba(255, 255, 255, 0.015);
          border: 1px dashed var(--border);
          border-radius: 6px;
          padding: 6px 10px;
          font-family: var(--font-mono);
          font-size: 12px;
        }
        .ld-mock-alert-badge {
          font-size: 12px;
          font-weight: 700;
          padding: 1px 4px;
          border-radius: 4px;
          text-transform: uppercase;
          letter-spacing: 0.02em;
          flex-shrink: 0;
          background: rgba(210, 153, 34, 0.1);
          border: 1px solid rgba(210, 153, 34, 0.2);
          color: var(--accent-yellow);
        }
        .ld-mock-alert-repo {
          color: #ffffff;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
          font-weight: 600;
          text-decoration: none;
        }
        .ld-mock-alert-repo:hover { color: var(--accent-yellow); }
        .ld-mock-alert-details {
          color: var(--text-muted);
          margin-left: auto;
          flex-shrink: 0;
        }

        /* Skeletons */
        .ld-skeleton-row { height: 38px; border-bottom: 1px solid var(--border); display: flex; align-items: center; padding: 0 14px; }
        .ld-skeleton-cell { background: var(--bg-elevated); border-radius: 3px; height: 12px; animation: pulse 1.5s infinite; }
        @keyframes pulse {
          0% { opacity: 0.6; }
          50% { opacity: 0.3; }
          100% { opacity: 0.6; }
        }

        /* How it works */
        .ld-how-section { padding: 40px 0; border-top: 1px solid var(--border); margin-bottom: 40px; }
        .ld-how-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin-top: 24px; }
        @media (max-width: 768px) {
          .ld-how-grid { grid-template-columns: 1fr; }
        }
        .ld-how-card {
          background: var(--bg-surface); border: 1px solid var(--border); border-radius: 8px;
          padding: 20px; text-align: left; position: relative;
        }
        .ld-how-num {
          font-size: 32px; font-weight: 900; color: var(--accent-yellow); opacity: 0.1;
          position: absolute; top: 12px; right: 16px; line-height: 1;
        }
        .ld-how-card h3 { font-size: 13px; font-weight: 700; margin-bottom: 8px; color: #ffffff; }
        .ld-how-card p { font-size: 12px; color: var(--text-secondary); line-height: 1.6; }

        /* Digest CTA */
        .ld-digest-card {
          background: var(--bg-surface); border: 1px solid var(--border); border-radius: 12px;
          padding: 36px; text-align: center; margin-bottom: 56px;
        }
        .ld-digest-form {
          display: flex; gap: 10px; max-width: 460px; margin: 20px auto 0; flex-wrap: wrap;
        }
        .ld-digest-input {
          flex: 1; min-width: 220px; padding: 9px 12px; border-radius: 6px;
          border: 1px solid var(--border); background: var(--bg-primary); color: var(--text-primary);
          font-size: 13px; outline: none;
        }
        .ld-digest-input:focus { border-color: var(--accent-yellow); }

        /* Footer */
        .ld-footer {
          border-top: 1px solid var(--border);
          padding: 48px 0 28px;
          display: flex;
          flex-direction: column;
          gap: 32px;
          font-size: 12px;
          color: var(--text-secondary);
        }
        .ld-footer-grid {
          display: grid;
          grid-template-columns: repeat(4, 1fr);
          gap: 24px;
        }
        @media (max-width: 768px) {
          .ld-footer-grid { grid-template-columns: repeat(2, 1fr); }
        }
        @media (max-width: 480px) {
          .ld-footer-grid { grid-template-columns: 1fr; }
        }
        .ld-footer-col { display: flex; flex-direction: column; gap: 12px; }
        .ld-footer-col-title {
          font-size: 12px; font-weight: 700; color: #ffffff;
          text-transform: uppercase; letter-spacing: 0.05em;
        }
        .ld-footer-col-links { display: flex; flex-direction: column; gap: 8px; }
        .ld-footer-col-links a {
          color: var(--text-secondary); text-decoration: none; transition: color 0.15s; font-size: 12px;
        }
        .ld-footer-col-links a:hover { color: var(--accent-yellow); }
        .ld-footer-bottom {
          border-top: 1px solid rgba(255, 255, 255, 0.03);
          padding-top: 20px;
          display: flex;
          justify-content: space-between;
          align-items: center;
          flex-wrap: wrap;
          gap: 16px;
          color: var(--text-muted);
          font-size: 12px;
        }
        .ld-footer-telemetry { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
        .ld-telemetry-item { display: inline-flex; align-items: center; gap: 4px; }
      `}</style>

      {/* ── NAV ── */}
      <nav className="ld-nav">
        <Link href="/" className="ld-logo" style={{ gap: "6px" }}>
          <Logo size={24} />
          Repodar
        </Link>
        <div className="ld-nav-right">
          <Link href="/sign-in" className="ld-btn-ghost">Sign In</Link>
          <Link href="/radar" className="ld-btn-solid">Open Live Radar</Link>
        </div>
      </nav>

      {/* ── MAIN CONTAINER ── */}
      <div className="ld-container">
        {/* ── SECTION 1: HERO ── */}
        <header className="ld-hero">
          <div className="ld-badge">
            <span className="ld-badge-dot" />
            Live Open-Source Telemetry
          </div>
          <h1 className="ld-h1">
            GitHub Trending shows what already peaked. <em>Repodar shows what&apos;s about to.</em>
          </h1>
          <p className="ld-desc">
            Track star acceleration, early-stage breakouts (&lt;1,000 stars), and maintenance health across open-source repositories—free, no login required.
          </p>
          <div className="ld-hero-ctas">
            <Link href="/radar" className="ld-btn-solid">Open Live Radar</Link>
            <Link href="/early-radar" className="ld-btn-ghost">Explore Early Breakouts →</Link>
          </div>
        </header>

        {/* ── TELEMETRY UNAVAILABLE BANNER ── */}
        {isWarmingUp && (
          <div
            role="status"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: "12px",
              flexWrap: "wrap",
              padding: "12px 16px",
              marginBottom: "24px",
              borderRadius: "10px",
              background: "rgba(210, 153, 34, 0.08)",
              border: "1px solid rgba(210, 153, 34, 0.28)",
              color: "var(--text-primary)",
              fontSize: "13px",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
              <span
                style={{
                  width: "8px",
                  height: "8px",
                  borderRadius: "50%",
                  background: "var(--accent-yellow)",
                  display: "inline-block",
                  animation: "pulse 1.5s infinite",
                  flexShrink: 0,
                }}
              />
              <span>
                <strong>Live telemetry is temporarily unreachable.</strong> Retry.
              </span>
            </div>
            <button
              onClick={retrySnapshot}
              disabled={snapshotFetching}
              className="ld-btn-ghost"
              style={{ border: "1px solid rgba(210, 153, 34, 0.4)", color: "var(--accent-yellow)" }}
            >
              {snapshotFetching ? "Retrying…" : "Retry"}
            </button>
          </div>
        )}

        {/* ── SECTION 2: SIDE-BY-SIDE INTERACTIVE LAYOUT ── */}
        <div className="ld-preview-section" id="grid">
          {/* LEFT: Dynamic Intelligence Grid */}
          <div className="ld-grid-panel">
            <h2 className="ld-grid-title">Live Breakout Feed</h2>
            <span className="ld-grid-subtitle">Real-time repository scoring and acceleration snapshots.</span>

            <div className="ld-tabs">
              <button
                onClick={() => setGridTab("breakouts")}
                className={`ld-tab ${gridTab === "breakouts" ? "active" : ""}`}
              >
                Top Breakouts
              </button>
              <button
                onClick={() => setGridTab("gems")}
                className={`ld-tab ${gridTab === "gems" ? "active" : ""}`}
              >
                Early Gems
              </button>
              <button
                onClick={() => setGridTab("new")}
                className={`ld-tab ${gridTab === "new" ? "active" : ""}`}
              >
                Recently Indexed
              </button>
            </div>

            <div className="ld-table-container">
              {isGridLoading ? (
                <div>
                  {[...Array(6)].map((_, i) => (
                    <div key={i} className="ld-skeleton-row">
                      <div className="ld-skeleton-cell" style={{ width: "8%", marginRight: "12px" }} />
                      <div className="ld-skeleton-cell" style={{ width: "40%", marginRight: "12px" }} />
                      <div className="ld-skeleton-cell" style={{ width: "20%", marginRight: "12px" }} />
                      <div className="ld-skeleton-cell" style={{ width: "20%" }} />
                    </div>
                  ))}
                </div>
              ) : isGridError ? (
                <div style={{ padding: "32px 20px", textAlign: "center", display: "flex", flexDirection: "column", alignItems: "center", gap: "10px" }}>
                  <span style={{ fontSize: "12px", color: "var(--accent-yellow)" }}>
                    Live telemetry is temporarily unreachable. Retry.
                  </span>
                  <button onClick={retrySnapshot} disabled={snapshotFetching} className="ld-btn-ghost" style={{ border: "1px solid var(--border)" }}>
                    {snapshotFetching ? "Retrying…" : "Retry"}
                  </button>
                </div>
              ) : (
                <table className="ld-table">
                  <thead>
                    <tr>
                      <th className="ld-th ld-col-rank" style={{ width: "8%" }}>#</th>
                      <th className="ld-th" style={{ width: "45%" }}>Repository</th>
                      <th className="ld-th" style={{ width: "25%" }}>
                        <span
                          style={{ cursor: "help", borderBottom: "1px dotted var(--text-muted)" }}
                          title="Overall maintenance health rating based on active contributor trends, issue closures, and release frequency."
                        >
                          Health
                        </span>
                        <Link href="/docs#sustainability" style={{ marginLeft: "4px", fontSize: "12px", color: "var(--accent-yellow)", textDecoration: "none" }}>(?)</Link>
                      </th>
                      <th className="ld-th" style={{ width: "22%", textAlign: "right" }}>
                        {rows[0]?.metricLabel || "Metric"}
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.slice(0, 8).map((row, idx) => (
                      <tr key={row.repo_id || idx} className="ld-tr">
                        <td className="ld-td ld-col-rank" style={{ fontWeight: 600, color: "var(--text-muted)" }}>
                          {idx + 1}
                        </td>
                        <td className="ld-td">
                          <Link href={`/repo/${row.owner}/${row.name}`} className="ld-repo-link">
                            {row.owner}/{row.name}
                          </Link>
                          <div style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "2px" }}>
                            {row.category}{row.language ? ` • ${row.language}` : ""}
                          </div>
                        </td>
                        <td className="ld-td">
                          <HealthBadge label={row.sustainabilityLabel} />
                        </td>
                        <td className="ld-td" style={{ fontWeight: 600, color: "var(--text-primary)", textAlign: "right", whiteSpace: "nowrap" }}>
                          {row.metricValue}
                        </td>
                      </tr>
                    ))}
                    {rows.length === 0 && (
                      <tr>
                        <td className="ld-td" colSpan={4} style={{ textAlign: "center", padding: "24px 0", color: "var(--text-muted)" }}>
                          No active repositories returned yet.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              )}
            </div>

            <div style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "10px" }}>
              Click any repository to inspect star velocity, acceleration, and maintenance health.
            </div>
          </div>

          {/* RIGHT: Live Ecosystem Overview */}
          <div className="ld-preview-browser">
            <div className="ld-browser-header">
              <div className="ld-browser-dots">
                <span className="ld-browser-dot" style={{ background: "#ff5f56" }} />
                <span className="ld-browser-dot" style={{ background: "#ffbd2e" }} />
                <span className="ld-browser-dot" style={{ background: "#27c93f" }} />
              </div>
              <div className="ld-browser-address">repodar / overview</div>
            </div>

            <div className="ld-browser-body">
              <div className="ld-mock-header">
                <span className="ld-mock-title">Ecosystem Overview</span>
                <Link href="/overview" className="ld-mock-badge" style={{ textDecoration: "none" }}>
                  Live Telemetry
                </Link>
              </div>

              {/* Bento Stats */}
              {overviewError ? (
                <div className="ld-mock-stat-card" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "12px" }}>
                  <span style={{ fontSize: "12px", color: "var(--text-secondary)" }}>
                    Live telemetry is temporarily unreachable. Retry.
                  </span>
                  <button onClick={retrySnapshot} disabled={snapshotFetching} className="ld-btn-ghost" style={{ border: "1px solid var(--border)" }}>
                    {snapshotFetching ? "Retrying…" : "Retry"}
                  </button>
                </div>
              ) : (
                <div className="ld-mock-stats">
                  <div className="ld-mock-stat-card">
                    <div className="ld-mock-stat-label">Monitored</div>
                    <div className="ld-mock-stat-val">
                      {overviewLoading ? (
                        <div className="ld-skeleton-cell" style={{ width: "60%", height: "18px", marginTop: "4px" }} />
                      ) : overview ? (
                        overview.total_repos.toLocaleString()
                      ) : (
                        "—"
                      )}
                    </div>
                    <div className="ld-mock-stat-trend">
                      {overviewLoading
                        ? "Loading…"
                        : overview && overview.discovered_repos > 0
                          ? `+${overview.discovered_repos.toLocaleString("en-US")} discovered`
                          : "Active tracked"}
                    </div>
                  </div>
                  <div className="ld-mock-stat-card">
                    <div className="ld-mock-stat-label">Healthy</div>
                    <div className="ld-mock-stat-val">
                      {overviewLoading ? (
                        <div className="ld-skeleton-cell" style={{ width: "55%", height: "18px", marginTop: "4px" }} />
                      ) : overview ? (
                        overview.healthy_repos.toLocaleString()
                      ) : (
                        "—"
                      )}
                    </div>
                    <div className="ld-mock-stat-trend" style={{ color: "var(--accent-yellow)" }}>GREEN RATED</div>
                  </div>
                  <div className="ld-mock-stat-card">
                    <div className="ld-mock-stat-label">Healthy Share</div>
                    <div className="ld-mock-stat-val">
                      {overviewLoading ? (
                        <div className="ld-skeleton-cell" style={{ width: "50%", height: "18px", marginTop: "4px" }} />
                      ) : (
                        healthyRatio ?? "—"
                      )}
                    </div>
                    <div className="ld-mock-stat-trend">COMPUTED</div>
                  </div>
                </div>
              )}

              {/* Weekly Brief */}
              <div className="ld-mock-intel">
                <div className="ld-mock-intel-title">
                  <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--accent-green)", display: "inline-block" }} />
                  Latest Weekly Insight Brief
                </div>
                <div className="ld-mock-intel-text">
                  {reportLoading ? (
                    <div className="ld-skeleton-cell" style={{ width: "100%", height: "28px", marginTop: "4px" }} />
                  ) : reportError ? (
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: "8px" }}>
                      <span>Live telemetry is temporarily unreachable. Retry.</span>
                      <button onClick={retrySnapshot} disabled={snapshotFetching} className="ld-btn-ghost" style={{ border: "1px solid var(--border)", padding: "2px 8px" }}>
                        {snapshotFetching ? "Retrying…" : "Retry"}
                      </button>
                    </div>
                  ) : weeklyReport?.strategic_insight ? (
                    weeklyReport.strategic_insight.length > 180
                      ? weeklyReport.strategic_insight.slice(0, 177) + "..."
                      : weeklyReport.strategic_insight
                  ) : (
                    "No weekly brief published yet."
                  )}
                </div>
              </div>

              {/* Live Category metrics list */}
              <div className="ld-mock-categories">
                <div
                  style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.02em", marginBottom: "4px" }}
                >
                  Category Accelerations
                </div>
                {overviewLoading ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                    {[...Array(3)].map((_, i) => (
                      <div key={i} className="ld-skeleton-cell" style={{ height: "34px", width: "100%" }} />
                    ))}
                  </div>
                ) : overview?.category_growth && overview.category_growth.length > 0 ? (
                  overview.category_growth.slice(0, 3).map((cat, idx) => (
                    <div key={idx} className="ld-mock-cat-row">
                      <div className="ld-mock-cat-header">
                        <span className="ld-mock-cat-name">{cat.category}</span>
                        <span
                          className="ld-mock-cat-growth"
                          style={{ color: cat.mom_growth_pct == null ? "var(--text-muted)" : cat.mom_growth_pct >= 0 ? "var(--accent-green)" : "var(--accent-red)" }}
                        >
                          {cat.mom_growth_pct == null
                            ? "not enough data"
                            : `${cat.mom_growth_pct >= 0 ? "+" : ""}${cat.mom_growth_pct.toFixed(1)}%`}
                        </span>
                      </div>
                      <div className="ld-mock-progress-bg">
                        <div className="ld-mock-progress-bar" style={{ width: `${Math.min(100, Math.max(10, cat.trend_composite * 100))}%`, background: cat.mom_growth_pct == null ? "var(--text-muted)" : cat.mom_growth_pct >= 0 ? "var(--accent-yellow)" : "var(--accent-red)" }} />
                      </div>
                    </div>
                  ))
                ) : (
                  <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                    {overview?.category_cache_status === "miss"
                      ? "Category data is being prepared."
                      : "Category growth metrics will appear after ingestion completes."}
                  </div>
                )}
              </div>

              {/* Live Radar Event Stream */}
              <div className="ld-mock-alerts">
                <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-muted)", textTransform: "uppercase", letterSpacing: "0.02em", marginBottom: "2px" }}>
                  Recent Breakout Signals
                </div>
                {alertsLoading ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
                    {[...Array(3)].map((_, i) => (
                      <div key={i} className="ld-skeleton-cell" style={{ height: "28px", width: "100%" }} />
                    ))}
                  </div>
                ) : alertsError ? (
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: "12px", color: "var(--text-muted)" }}>
                    <span>Live telemetry is temporarily unreachable. Retry.</span>
                    <button onClick={retrySnapshot} disabled={snapshotFetching} className="ld-btn-ghost" style={{ border: "1px solid var(--border)", padding: "2px 8px" }}>
                      {snapshotFetching ? "Retrying…" : "Retry"}
                    </button>
                  </div>
                ) : recentAlerts && recentAlerts.length > 0 ? (
                  (() => {
                    const seenNames = new Set<string>();
                    const uniqueAlerts = recentAlerts.filter((a) => {
                      const key = (a.name || "").trim().toLowerCase();
                      if (!key || seenNames.has(key)) return false;
                      seenNames.add(key);
                      return true;
                    });
                    return uniqueAlerts.slice(0, 3).map((alert) => (
                      <div key={alert.id} className="ld-mock-alert-row">
                        <span className="ld-mock-alert-badge">{alert.alert_type.replace(/_/g, " ")}</span>
                        <Link href={`/repo/${alert.owner}/${alert.name}`} className="ld-mock-alert-repo">
                          {alert.owner}/{alert.name}
                        </Link>
                        <span className="ld-mock-alert-details">
                          {Number.isFinite(alert.metric_value) ? alert.metric_value.toFixed(2) : `${alert.window_days}d`}
                        </span>
                      </div>
                    ));
                  })()
                ) : (
                  <div style={{ fontSize: "12px", color: "var(--text-muted)" }}>
                    No recent alerts triggered.
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>

        {/* ── SECTION 3: HOW IT WORKS ── */}
        <section className="ld-how-section">
          <h2 className="ld-section-title" style={{ fontSize: "20px", fontWeight: 700, color: "#ffffff", textAlign: "center", marginBottom: "6px" }}>
            Continuous Ingestion. Clear Signals.
          </h2>
          <p className="ld-desc" style={{ textAlign: "center", marginBottom: "32px" }}>
            Repodar measures velocity, acceleration, and maintainer health so you spot durable winners early.
          </p>

          <div className="ld-how-grid">
            <div className="ld-how-card">
              <div className="ld-how-num">01</div>
              <h3>Continuous GitHub Telemetry</h3>
              <p>We index stars, forks, commits, releases, and issue activity across tracked and auto-discovered repositories.</p>
            </div>
            <div className="ld-how-card">
              <div className="ld-how-num">02</div>
              <h3>Star Acceleration &amp; Early Radar</h3>
              <p>We compute second-derivative star acceleration to surface sub-1,000-star breakouts before they hit GitHub Trending.</p>
            </div>
            <div className="ld-how-card">
              <div className="ld-how-num">03</div>
              <h3>Sustainability Diagnostics</h3>
              <p>We evaluate contributor growth, release cadence, and issue close rates to score long-term maintenance health.</p>
            </div>
          </div>
        </section>

        {/* ── SECTION 4: WEEKLY DIGEST SUBSCRIBE ── */}
        {digestEnabled && (
          <section className="ld-digest-card">
            <h2 style={{ fontSize: "20px", fontWeight: 700, color: "#ffffff", marginBottom: "8px" }}>
              Get the weekly breakout digest
            </h2>
            <p className="ld-desc" style={{ marginBottom: 0 }}>
              Every Monday: top accelerating repositories, early-stage gems, and sustainability alerts—free, no account needed.
            </p>
            <form onSubmit={handleSubscribe} className="ld-digest-form">
              <input
                type="email"
                required
                value={digestEmail}
                onChange={(e) => setDigestEmail(e.target.value)}
                placeholder="you@example.com"
                className="ld-digest-input"
                aria-label="Email address for weekly digest"
              />
              <button type="submit" disabled={subscribing} className="ld-btn-solid">
                {subscribing ? "Subscribing..." : "Subscribe"}
              </button>
            </form>
            {subscribeFeedback && (
              <p style={{ marginTop: "12px", fontSize: "12px", color: subscribeFeedback.ok ? "var(--accent-green)" : "var(--accent-red)" }}>
                {subscribeFeedback.text}
              </p>
            )}
          </section>
        )}

        {/* ── FOOTER ── */}
        <footer className="ld-footer">
          <div className="ld-footer-grid">
            <div className="ld-footer-col">
              <span className="ld-footer-col-title">Product</span>
              <div className="ld-footer-col-links">
                <Link href="/radar">App Dashboard</Link>
                <Link href="/early-radar">Early-Stage Radar</Link>
                <Link href="/leaderboard">Leaderboard</Link>
                <Link href="/compare">Compare Tool</Link>
              </div>
            </div>

            <div className="ld-footer-col">
              <span className="ld-footer-col-title">Resources</span>
              <div className="ld-footer-col-links">
                <Link href="/docs">Methodology Docs</Link>
                <Link href="/weekly">Weekly Snapshots</Link>
                <Link href="/orgs">Org Health Scanner</Link>
                <Link href="/changelog">Changelog</Link>
              </div>
            </div>

            <div className="ld-footer-col">
              <span className="ld-footer-col-title">Legal</span>
              <div className="ld-footer-col-links">
                <Link href="/privacy">Privacy Policy</Link>
                <Link href="/terms">Terms of Service</Link>
              </div>
            </div>

            <div className="ld-footer-col">
              <span className="ld-footer-col-title">Connect</span>
              <div className="ld-footer-col-links">
                <a href="https://github.com/saikumargudelly/repodar" target="_blank" rel="noopener noreferrer">GitHub Repository</a>
                <a href="https://x.com/g_saikumar_" target="_blank" rel="noopener noreferrer">X (Twitter)</a>
                <a href="https://www.linkedin.com/in/saikumar-gudelly" target="_blank" rel="noopener noreferrer">LinkedIn</a>
                <span style={{ fontSize: "12px", color: "var(--text-muted)", marginTop: "4px" }}>
                  Built by <span style={{ color: "#ffffff", fontWeight: 600 }}>Saikumar Gudelly</span>
                </span>
              </div>
            </div>
          </div>

          <div className="ld-footer-bottom">
            <div>© {mounted ? new Date().getFullYear() : "2026"} Repodar. Open-Source Ecosystem Telemetry.</div>
            <div className="ld-footer-telemetry">
              <div className="ld-telemetry-item">
                <span style={{ width: "6px", height: "6px", borderRadius: "50%", background: "var(--accent-green)", display: "inline-block" }} />
                <span>Telemetry Active</span>
              </div>
              <span>•</span>
              <span>{overview?.total_repos ? `${overview.total_repos.toLocaleString()} Repos Monitored` : "Open-Source Radar"}</span>
              <span>•</span>
              <span>Last Sync: {formatAsOfTimestamp(overview?.as_of)}</span>
            </div>
          </div>
        </footer>
      </div>
    </div>
  );
}
