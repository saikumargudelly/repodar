"use client";

import React, { useState, useRef, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { HealthBadge } from "./HealthBadge";
import { useToast } from "@/components/ToastProvider";

interface RepoHeaderProps {
  repo: any;
  watchStatus: any;
  toggleWatch: () => void;
  pinned: boolean;
  setPinned: (pinned: boolean) => void;
  latest: any;
  trendChangePct: number;
  velChangePct: number;
}

const BACKEND_URL = (process.env.NEXT_PUBLIC_API_URL?.trim() || "http://localhost:8000").replace(/\/+$/, "");
const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL?.trim() || "https://repodar.vercel.app").replace(/\/+$/, "");

function formatDateFriendly(dateStr: string) {
  if (!dateStr) return "N/A";
  try {
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return dateStr;
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    return `${months[d.getMonth()]} ${d.getDate()}, ${d.getFullYear()}`;
  } catch {
    return dateStr;
  }
}

export function RepoHeader({
  repo,
  watchStatus,
  toggleWatch,
  pinned,
  setPinned,
  latest,
}: RepoHeaderProps) {
  const { showToast } = useToast();
  const [badgeOpen, setBadgeOpen] = useState(false);
  const [shareOpen, setShareOpen] = useState(false);
  const [copiedBadge, setCopiedBadge] = useState(false);
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [mounted, setMounted] = useState(false);
  const [badgePos, setBadgePos] = useState<{ top: number; right: number; width: number }>({
    top: 0,
    right: 16,
    width: 340,
  });
  const [sharePos, setSharePos] = useState<{ top: number; right: number }>({ top: 0, right: 16 });
  const badgeRef = useRef<HTMLDivElement>(null);
  const badgePopoverRef = useRef<HTMLDivElement>(null);
  const shareRef = useRef<HTMLDivElement>(null);
  const sharePopoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setMounted(true);
  }, []);

  const updatePopoverPositions = useCallback(() => {
    if (badgeRef.current) {
      const rect = badgeRef.current.getBoundingClientRect();
      const vw = window.innerWidth;
      const width = Math.min(340, vw - 24);
      const right = Math.min(Math.max(12, vw - rect.right), vw - width - 12);
      setBadgePos({ top: rect.bottom + 8, right, width });
    }
    if (shareRef.current) {
      const rect = shareRef.current.getBoundingClientRect();
      const vw = window.innerWidth;
      const right = Math.min(Math.max(12, vw - rect.right), vw - 222);
      setSharePos({ top: rect.bottom + 8, right });
    }
  }, []);

  useEffect(() => {
    if (!badgeOpen && !shareOpen) return;
    updatePopoverPositions();
    window.addEventListener("resize", updatePopoverPositions);
    window.addEventListener("scroll", updatePopoverPositions, true);
    return () => {
      window.removeEventListener("resize", updatePopoverPositions);
      window.removeEventListener("scroll", updatePopoverPositions, true);
    };
  }, [badgeOpen, shareOpen, updatePopoverPositions]);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        badgeRef.current &&
        !badgeRef.current.contains(target) &&
        (!badgePopoverRef.current || !badgePopoverRef.current.contains(target))
      ) {
        setBadgeOpen(false);
      }
      if (
        shareRef.current &&
        !shareRef.current.contains(target) &&
        (!sharePopoverRef.current || !sharePopoverRef.current.contains(target))
      ) {
        setShareOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const getVelocityText = (vel: number) => {
    if (vel >= 10) return "Growing";
    if (vel >= 1) return "Stable";
    return "Flat";
  };

  const getSustainabilityText = (score: number) => {
    if (score >= 0.7) return "Healthy";
    if (score >= 0.4) return "Medium Risk";
    return "High Risk";
  };

  const contributorCount = latest?.contributors ?? 0;
  const lastFetched = repo.last_fetched_at ? formatDateFriendly(repo.last_fetched_at) : "Recent";

  const badgeSvgUrl = `${BACKEND_URL}/widget/badge/${repo.owner}/${repo.name}.svg`;
  const repoPageUrl =
    typeof window !== "undefined"
      ? `${window.location.origin}/repo/${repo.owner}/${repo.name}`
      : `${SITE_URL}/repo/${repo.owner}/${repo.name}`;
  const badgeMarkdown = `[![Repodar Trend](${badgeSvgUrl})](${SITE_URL}/repo/${repo.owner}/${repo.name})`;
  const xShareUrl = `https://twitter.com/intent/tweet?text=${encodeURIComponent(
    `Tracking ${repo.owner}/${repo.name} momentum and maintenance health on Repodar`
  )}&url=${encodeURIComponent(repoPageUrl)}`;

  const handleCopyBadge = async () => {
    try {
      await navigator.clipboard.writeText(badgeMarkdown);
      setCopiedBadge(true);
      showToast("README badge Markdown copied!", "success");
      setTimeout(() => setCopiedBadge(false), 2000);
    } catch {
      showToast("Could not copy badge Markdown.", "error");
    }
  };

  const handleCopyUrl = async () => {
    try {
      await navigator.clipboard.writeText(repoPageUrl);
      setCopiedUrl(true);
      showToast("Repository URL copied!", "success");
      setTimeout(() => setCopiedUrl(false), 2000);
    } catch {
      showToast("Could not copy URL.", "error");
    }
  };

  return (
    <div
      className="repo-hero-container"
      style={{
        display: "flex",
        flexDirection: "column",
        padding: "16px 20px",
        background: "rgba(38, 37, 36, 0.2)",
        border: "1px solid var(--border)",
        borderRadius: "8px",
        boxShadow: "0 4px 12px rgba(0, 0, 0, 0.1)",
        backdropFilter: "blur(8px)",
        WebkitBackdropFilter: "blur(8px)",
        position: "relative",
        zIndex: 20,
      }}
    >
      {/* Row 1: Title & Action Buttons */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "16px", flexWrap: "wrap" }}>
        <div style={{ display: "flex", alignItems: "center", gap: "10px", flexWrap: "wrap" }}>
          <h1
            style={{
              fontSize: "20px",
              fontWeight: 700,
              color: "var(--text-primary)",
              fontFamily: "var(--font-sans)",
              letterSpacing: "-0.02em",
              margin: 0,
            }}
          >
            {repo.owner}/<span style={{ color: "var(--text-secondary)", fontWeight: 400 }}>{repo.name}</span>
          </h1>
          {repo.sustainability_label && <HealthBadge label={repo.sustainability_label} />}
        </div>

        {/* Action Buttons */}
        <div style={{ display: "inline-flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
          <button
            onClick={toggleWatch}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              padding: "6px 12px",
              borderRadius: "6px",
              border: watchStatus?.watching ? "1px solid var(--accent-green)" : "1px solid var(--border)",
              background: watchStatus?.watching ? "rgba(63, 185, 80, 0.1)" : "rgba(255, 255, 255, 0.02)",
              color: watchStatus?.watching ? "var(--accent-green)" : "var(--text-primary)",
              fontFamily: "var(--font-sans)",
              fontSize: "12px",
              fontWeight: 600,
              cursor: "pointer",
              transition: "all 0.15s ease",
            }}
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path><circle cx="12" cy="12" r="3"></circle></svg>
            {watchStatus?.watching ? "Watching" : "Watch"}
          </button>

          <button
            onClick={() => setPinned(!pinned)}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              padding: "6px 12px",
              borderRadius: "6px",
              border: pinned ? "1px solid var(--accent-yellow)" : "1px solid var(--border)",
              background: pinned ? "rgba(210, 153, 34, 0.1)" : "rgba(255, 255, 255, 0.02)",
              color: pinned ? "var(--accent-yellow)" : "var(--text-primary)",
              fontFamily: "var(--font-sans)",
              fontSize: "12px",
              fontWeight: 600,
              cursor: "pointer",
              transition: "all 0.15s ease",
            }}
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="12" y1="2" x2="22" y2="12"></line><path d="M12 2L2 12h10L12 2z"></path></svg>
            {pinned ? "Pinned" : "Pin"}
          </button>

          {/* Copy README Badge Popover */}
          <div ref={badgeRef} style={{ position: "relative" }}>
            <button
              onClick={() => {
                setBadgeOpen((o) => !o);
                setShareOpen(false);
              }}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "6px",
                padding: "6px 12px",
                borderRadius: "6px",
                border: badgeOpen ? "1px solid var(--accent-yellow)" : "1px solid var(--border)",
                background: badgeOpen ? "rgba(210, 153, 34, 0.12)" : "rgba(255, 255, 255, 0.02)",
                color: "var(--text-primary)",
                fontFamily: "var(--font-sans)",
                fontSize: "12px",
                fontWeight: 600,
                cursor: "pointer",
                transition: "all 0.15s ease",
              }}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="16 18 22 12 16 6" />
                <polyline points="8 6 2 12 8 18" />
              </svg>
              Copy README Badge
            </button>

            {mounted && badgeOpen && createPortal(
              <div
                ref={badgePopoverRef}
                style={{
                  position: "fixed",
                  right: `${badgePos.right}px`,
                  top: `${badgePos.top}px`,
                  width: `${badgePos.width}px`,
                  maxHeight: "calc(100vh - 24px)",
                  overflowY: "auto",
                  background: "var(--bg-surface)",
                  border: "1px solid var(--border)",
                  borderRadius: "8px",
                  padding: "14px",
                  boxShadow: "0 12px 32px rgba(0,0,0,0.5)",
                  zIndex: 1000,
                  display: "flex",
                  flexDirection: "column",
                  gap: "10px",
                }}
              >
                <div style={{ fontSize: "12px", fontWeight: 700, color: "var(--text-primary)" }}>
                  Embed Live Repodar Badge in README.md
                </div>
                <div style={{ padding: "10px", background: "var(--bg-primary)", border: "1px solid var(--border)", borderRadius: "6px", display: "flex", alignItems: "center", justifyContent: "center" }}>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={badgeSvgUrl}
                    alt={`Repodar Trend badge for ${repo.owner}/${repo.name}`}
                    style={{ height: "20px", maxWidth: "100%" }}
                  />
                </div>
                <pre
                  style={{
                    margin: 0,
                    padding: "8px 10px",
                    background: "var(--bg-primary)",
                    border: "1px solid var(--border)",
                    borderRadius: "6px",
                    fontFamily: "var(--font-mono)",
                    fontSize: "12px",
                    color: "var(--text-secondary)",
                    overflowX: "auto",
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-all",
                  }}
                >
                  {badgeMarkdown}
                </pre>
                <button
                  onClick={() => void handleCopyBadge()}
                  style={{
                    padding: "7px 12px",
                    borderRadius: "6px",
                    border: "none",
                    background: "var(--accent-yellow)",
                    color: "#1e1d1c",
                    fontSize: "12px",
                    fontWeight: 700,
                    cursor: "pointer",
                  }}
                >
                  {copiedBadge ? "✓ Copied Markdown" : "Copy Markdown"}
                </button>
              </div>,
              document.body
            )}
          </div>

          {/* Share Popover */}
          <div ref={shareRef} style={{ position: "relative" }}>
            <button
              onClick={() => {
                setShareOpen((o) => !o);
                setBadgeOpen(false);
              }}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "6px",
                padding: "6px 12px",
                borderRadius: "6px",
                border: shareOpen ? "1px solid var(--text-muted)" : "1px solid var(--border)",
                background: shareOpen ? "var(--bg-elevated)" : "rgba(255, 255, 255, 0.02)",
                color: "var(--text-primary)",
                fontFamily: "var(--font-sans)",
                fontSize: "12px",
                fontWeight: 600,
                cursor: "pointer",
                transition: "all 0.15s ease",
              }}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="18" cy="5" r="3" />
                <circle cx="6" cy="12" r="3" />
                <circle cx="18" cy="19" r="3" />
                <line x1="8.59" y1="13.51" x2="15.42" y2="17.49" />
                <line x1="15.41" y1="6.51" x2="8.59" y2="10.49" />
              </svg>
              Share
            </button>

            {mounted && shareOpen && createPortal(
              <div
                ref={sharePopoverRef}
                style={{
                  position: "fixed",
                  right: `${sharePos.right}px`,
                  top: `${sharePos.top}px`,
                  width: "210px",
                  background: "var(--bg-surface)",
                  border: "1px solid var(--border)",
                  borderRadius: "8px",
                  padding: "6px",
                  boxShadow: "0 12px 32px rgba(0,0,0,0.5)",
                  zIndex: 1000,
                  display: "flex",
                  flexDirection: "column",
                  gap: "4px",
                }}
              >
                <button
                  onClick={() => void handleCopyUrl()}
                  style={{
                    textAlign: "left",
                    padding: "8px 10px",
                    borderRadius: "6px",
                    border: "none",
                    background: "transparent",
                    color: "var(--text-primary)",
                    fontSize: "12px",
                    fontWeight: 600,
                    cursor: "pointer",
                  }}
                >
                  {copiedUrl ? "✓ URL Copied" : "Copy Repo Link"}
                </button>
                <a
                  href={xShareUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() => setShareOpen(false)}
                  style={{
                    textAlign: "left",
                    padding: "8px 10px",
                    borderRadius: "6px",
                    color: "var(--text-primary)",
                    fontSize: "12px",
                    fontWeight: 600,
                    textDecoration: "none",
                  }}
                >
                  ↗ Share on X
                </a>
              </div>,
              document.body
            )}
          </div>

          <a
            href={repo.github_url}
            target="_blank"
            rel="noopener noreferrer"
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              padding: "6px 12px",
              borderRadius: "6px",
              border: "1px solid var(--border)",
              background: "rgba(255, 255, 255, 0.02)",
              color: "var(--text-primary)",
              fontFamily: "var(--font-sans)",
              fontSize: "12px",
              fontWeight: 600,
              cursor: "pointer",
              transition: "all 0.15s ease",
              textDecoration: "none",
            }}
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><path d="M12 0c-6.626 0-12 5.373-12 12 0 5.302 3.438 9.8 8.207 11.387.599.111.793-.261.793-.577v-2.234c-3.338.726-4.033-1.416-4.033-1.416-.546-1.387-1.333-1.756-1.333-1.756-1.089-.745.083-.729.083-.729 1.205.084 1.839 1.237 1.839 1.237 1.07 1.834 2.807 1.304 3.492.997.107-.775.418-1.305.762-1.604-2.665-.305-5.467-1.334-5.467-5.931 0-1.311.469-2.381 1.236-3.221-.124-.303-.535-1.524.117-3.176 0 0 1.008-.322 3.301 1.23.957-.266 1.983-.399 3.003-.404 1.02.005 2.047.138 3.006.404 2.291-1.552 3.297-1.23 3.297-1.23.653 1.653.242 2.874.118 3.176.77.84 1.235 1.911 1.235 3.221 0 4.609-2.807 5.624-5.479 5.921.43.372.823 1.102.823 2.222v3.293c0 .319.192.694.801.576 4.765-1.589 8.199-6.086 8.199-11.386 0-6.627-5.373-12-12-12z"/></svg>
            GitHub
          </a>
        </div>
      </div>

      {/* Row 2: Description */}
      <p
        style={{
          fontSize: "13px",
          color: "var(--text-secondary)",
          marginTop: "10px",
          marginBottom: "12px",
          lineHeight: "1.5",
          maxWidth: "900px",
        }}
      >
        {repo.description || "No project description available in database."}
      </p>

      {/* Row 3: Divider */}
      <div style={{ borderTop: "1px solid var(--border)", margin: "4px 0 12px 0" }} />

      {/* Row 4: High-Density Intelligence Snapshot Strip */}
      <div
        className="grid grid-cols-2 md:grid-cols-5 gap-4"
        style={{
          fontFamily: "var(--font-mono)",
          fontSize: "12px",
          color: "var(--text-muted)",
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
          <span style={{ fontSize: "12px", textTransform: "uppercase", color: "var(--text-muted)", letterSpacing: "0.04em" }}>Category</span>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "4px", alignItems: "center" }}>
            <span style={{ color: "var(--accent-blue)", fontWeight: 600 }}>{repo.category}</span>
            {repo.categories && repo.categories.filter((c: string) => c !== repo.category).map((c: string) => (
              <span key={c} style={{
                fontSize: "12px",
                color: "var(--text-muted)",
                background: "rgba(255, 255, 255, 0.05)",
                border: "1px solid var(--border)",
                padding: "1px 5px",
                borderRadius: "3px",
              }}>
                {c}
              </span>
            ))}
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "4px", minWidth: 0 }}>
          <span style={{ fontSize: "12px", textTransform: "uppercase", color: "var(--text-muted)", letterSpacing: "0.04em" }}>Health Status</span>
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", columnGap: "8px", rowGap: "2px" }}>
            <span style={{
              color: (repo.sustainability_score ?? 0) >= 0.7
                ? "var(--accent-green)"
                : (repo.sustainability_score ?? 0) >= 0.4
                  ? "var(--accent-yellow)"
                  : "var(--accent-red)",
              fontWeight: 600,
            }}>
              {getSustainabilityText(repo.sustainability_score ?? 0)}
            </span>
            <span style={{ fontSize: "12px", color: "var(--text-muted)", fontVariantNumeric: "tabular-nums" }}>
              ({repo.sustainability_score?.toFixed(2) ?? "—"})
            </span>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "4px", minWidth: 0 }}>
          <span style={{ fontSize: "12px", textTransform: "uppercase", color: "var(--text-muted)", letterSpacing: "0.04em" }}>Adoption Growth</span>
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", columnGap: "8px", rowGap: "2px" }}>
            <span style={{ color: "var(--text-primary)", fontWeight: 600 }}>
              {getVelocityText(repo.star_velocity_7d ?? 0)}
            </span>
            <span style={{ fontSize: "12px", color: "var(--text-muted)", fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>
              (+{repo.star_velocity_7d != null ? repo.star_velocity_7d.toLocaleString("en-US", { maximumFractionDigits: 1 }) : "—"}/d)
            </span>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "4px", minWidth: 0 }}>
          <span style={{ fontSize: "12px", textTransform: "uppercase", color: "var(--text-muted)", letterSpacing: "0.04em" }}>Community Scope</span>
          <span style={{ color: "var(--text-primary)", fontWeight: 600 }}>
            {contributorCount.toLocaleString()} committers
          </span>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "2px" }}>
          <span style={{ fontSize: "12px", textTransform: "uppercase", color: "var(--text-muted)", letterSpacing: "0.04em" }}>Last Ingested</span>
          <span style={{ color: "var(--text-primary)", fontWeight: 600 }}>{lastFetched}</span>
        </div>
      </div>
    </div>
  );
}
