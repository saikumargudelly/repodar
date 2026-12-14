"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { api, RadarRepo } from "@/lib/api";
import { Skeleton } from "@/components/ui/Skeleton";
import { RadarHeader } from "@/components/radar/RadarHeader";
import { BreakoutRace } from "@/components/radar/BreakoutRace";
import type { RaceMode } from "@/lib/breakoutRaceMath";
import { SignalLedger } from "@/components/radar/SignalLedger";
import { SignalDossierDrawer } from "@/components/radar/SignalDossierDrawer";
import {
  computeVerticalCounts,
  RadarSortKey,
  RadarStage,
  repoMatchesVertical,
} from "@/components/radar/radarConstants";

function downloadBlob(content: string, filename: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function exportCSV(data: Record<string, unknown>[], filename: string) {
  if (!data.length) return;
  const keys = Object.keys(data[0]);
  const rows = [
    keys.join(","),
    ...data.map((r) => keys.map((k) => JSON.stringify(r[k] ?? "")).join(",")),
  ];
  downloadBlob(rows.join("\n"), filename, "text/csv");
}

function exportJSON(data: Record<string, unknown>[], filename: string) {
  downloadBlob(JSON.stringify(data, null, 2), filename, "application/json");
}

export default function RadarClient() {
  const router = useRouter();
  const searchInputRef = useRef<HTMLInputElement>(null);

  const [stage, setStage] = useState<RadarStage>("early");
  const [vertical, setVertical] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [sortBy, setSortBy] = useState<RadarSortKey>("breakout_score");
  const [chartMode, setChartMode] = useState<RaceMode>("daily");

  const [hoveredRepoId, setHoveredRepoId] = useState<string | null>(null);
  const [focusedIndex, setFocusedIndex] = useState<number>(-1);
  const [dossierRepo, setDossierRepo] = useState<RadarRepo | null>(null);
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [page, setPage] = useState<number>(1);
  const PAGE_SIZE = 50;

  // Hydrate initial stage & vertical from URL query params.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const s = params.get("stage");
    if (s === "early" || s === "breakout" || s === "all") {
      setStage(s);
    }
    const v = params.get("vertical");
    if (v) setVertical(v);
  }, []);

  const syncUrlParams = useCallback((nextStage: RadarStage, nextVertical: string) => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    params.set("stage", nextStage);
    if (nextVertical && nextVertical !== "all") {
      params.set("vertical", nextVertical);
    } else {
      params.delete("vertical");
    }
    const qs = params.toString();
    window.history.replaceState(null, "", qs ? `/radar?${qs}` : "/radar");
  }, []);

  const {
    data: stageRows,
    isLoading: stageLoading,
    error: stageError,
    refetch: refetchStage,
  } = useQuery({
    queryKey: ["radar-v2", stage, sortBy],
    queryFn: () => api.getRadar(false, undefined, undefined, sortBy, "desc", 150, stage),
    staleTime: 5 * 60 * 1000,
  });

  const {
    data: verticalRows,
    isLoading: verticalLoading,
    error: verticalError,
    refetch: refetchVertical,
  } = useQuery({
    queryKey: ["radar-v2-vertical", stage, vertical, sortBy],
    queryFn: () => api.getRadar(false, undefined, vertical, sortBy, "desc", 150, stage),
    enabled: vertical !== "all",
    staleTime: 5 * 60 * 1000,
  });

  const verticalCounts = useMemo(() => {
    return computeVerticalCounts(stageRows ?? []);
  }, [stageRows]);

  const displayedRepos = useMemo(() => {
    const base =
      vertical === "all"
        ? (stageRows ?? [])
        : (verticalRows ?? (stageRows ?? []).filter((r) => repoMatchesVertical(r, vertical)));

    const q = searchQuery.trim().toLowerCase();
    const searched = q
      ? base.filter(
          (r) =>
            r.name.toLowerCase().includes(q) ||
            r.owner.toLowerCase().includes(q) ||
            (r.description ?? "").toLowerCase().includes(q) ||
            (r.primary_language ?? "").toLowerCase().includes(q)
        )
      : base;

    const sorted = [...searched];
    sorted.sort((a, b) => {
      if (sortBy === "age_days") {
        if (a.age_days == null && b.age_days == null) return 0;
        if (a.age_days == null) return 1;
        if (b.age_days == null) return -1;
        return a.age_days - b.age_days;
      }
      const valA = Number((a as unknown as Record<string, unknown>)[sortBy] ?? a.trend_score ?? 0);
      const valB = Number((b as unknown as Record<string, unknown>)[sortBy] ?? b.trend_score ?? 0);
      return valB - valA;
    });

    return sorted;
  }, [stageRows, verticalRows, vertical, searchQuery, sortBy]);

  const totalPages = Math.max(1, Math.ceil(displayedRepos.length / PAGE_SIZE));
  const paginatedRepos = useMemo(() => {
    const start = (page - 1) * PAGE_SIZE;
    return displayedRepos.slice(start, start + PAGE_SIZE);
  }, [displayedRepos, page]);

  useEffect(() => {
    setPage(1);
    setFocusedIndex(-1);
  }, [stage, vertical, searchQuery, sortBy]);

  useEffect(() => {
    if (paginatedRepos.length === 0) {
      setFocusedIndex(-1);
    } else if (focusedIndex >= paginatedRepos.length) {
      setFocusedIndex(paginatedRepos.length - 1);
    }
  }, [paginatedRepos.length, focusedIndex]);

  const dossierIndex = useMemo(() => {
    if (!dossierRepo) return -1;
    return paginatedRepos.findIndex((r) => r.repo_id === dossierRepo.repo_id);
  }, [dossierRepo, paginatedRepos]);

  const stepDossier = useCallback(
    (delta: -1 | 1) => {
      if (paginatedRepos.length === 0) return;
      const baseIdx = dossierIndex >= 0 ? dossierIndex : Math.max(0, focusedIndex);
      const nextIdx = Math.max(0, Math.min(paginatedRepos.length - 1, baseIdx + delta));
      const nextRepo = paginatedRepos[nextIdx];
      if (nextRepo) {
        setFocusedIndex(nextIdx);
        setDossierRepo(nextRepo);
      }
    },
    [paginatedRepos, dossierIndex, focusedIndex]
  );

  // Keyboard shortcuts: j/k, Enter, /, Esc. Space is intentionally unbound so it scrolls natively.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      const isEditable =
        tag === "input" ||
        tag === "textarea" ||
        tag === "select" ||
        Boolean(target?.isContentEditable);

      if (e.key === "Escape") {
        if (dossierRepo) {
          e.preventDefault();
          setDossierRepo(null);
          return;
        }
        if (isEditable && target) {
          target.blur();
        }
        return;
      }

      if (isEditable) return;

      if (e.key === "/") {
        e.preventDefault();
        searchInputRef.current?.focus();
        return;
      }

      if (paginatedRepos.length === 0) return;

      if (e.key === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        if (dossierRepo) {
          stepDossier(1);
        } else {
          setFocusedIndex((prev) => Math.min(paginatedRepos.length - 1, prev < 0 ? 0 : prev + 1));
        }
        return;
      }

      if (e.key === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        if (dossierRepo) {
          stepDossier(-1);
        } else {
          setFocusedIndex((prev) => Math.max(0, prev < 0 ? 0 : prev - 1));
        }
        return;
      }

      if (e.key === "Enter") {
        const idx = dossierIndex >= 0 ? dossierIndex : focusedIndex;
        const targetRepo = idx >= 0 ? paginatedRepos[idx] : undefined;
        if (targetRepo) {
          e.preventDefault();
          router.push(`/repo/${targetRepo.owner}/${targetRepo.name}`);
        }
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [paginatedRepos, dossierRepo, dossierIndex, focusedIndex, router, stepDossier]);

  const handleToggleCompare = useCallback((repo: RadarRepo) => {
    const slug = `${repo.owner}/${repo.name}`;
    setCompareIds((prev) => {
      if (prev.includes(slug)) {
        return prev.filter((id) => id !== slug);
      }
      if (prev.length >= 4) return prev;
      return [...prev, slug];
    });
  }, []);

  const exportRows = useMemo(() => {
    return displayedRepos.map((r) => ({
      repo: `${r.owner}/${r.name}`,
      category: r.category,
      language: r.primary_language ?? "",
      stars: r.stars,
      velocity_7d: r.star_velocity_7d,
      acceleration_ratio: r.acceleration_ratio ?? 0,
      breakout_percentile: r.breakout_percentile ?? 0,
      breakout_score: r.breakout_score ?? r.trend_score,
      trend_score: r.trend_score,
      sustainability: r.sustainability_status ?? r.sustainability_label,
      age_days: r.age_days,
    }));
  }, [displayedRepos]);

  const updatedAt = useMemo(() => {
    return (stageRows ?? []).find((r) => r.updated_at)?.updated_at ?? null;
  }, [stageRows]);

  const isLoading = stageLoading || (vertical !== "all" && verticalLoading && !verticalRows);
  const hasError = !isLoading && Boolean(vertical !== "all" ? verticalError : stageError);

  return (
    <div
      className="page-root page-fade-in"
      style={{
        display: "flex",
        flexDirection: "column",
        gap: "12px",
        paddingTop: "14px",
        paddingBottom: "64px",
      }}
    >
      <RadarHeader
        signalCount={displayedRepos.length}
        updatedAt={updatedAt}
        stage={stage}
        onStageChange={(next) => {
          setStage(next);
          syncUrlParams(next, vertical);
        }}
        vertical={vertical}
        onVerticalChange={(next) => {
          setVertical(next);
          syncUrlParams(stage, next);
        }}
        verticalCounts={verticalCounts}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        searchInputRef={searchInputRef}
        sortBy={sortBy}
        onSortChange={setSortBy}
        onExportCSV={() => exportCSV(exportRows, `repodar-radar-${stage}.csv`)}
        onExportJSON={() => exportJSON(exportRows, `repodar-radar-${stage}.json`)}
        hasRows={displayedRepos.length > 0}
        chartMode={chartMode}
        onChartModeChange={setChartMode}
      />

      {/* 7-Day Breakout Race Hero (250px, no card border) */}
      <BreakoutRace
        repos={displayedRepos}
        stage={stage}
        vertical={vertical}
        mode={chartMode}
        isLoading={isLoading}
        hoveredRepoId={hoveredRepoId}
        selectedRepoId={dossierRepo?.repo_id ?? null}
        onHoverRepo={setHoveredRepoId}
        onSelectRepo={(repo) => {
          const idx = paginatedRepos.findIndex((r) => r.repo_id === repo.repo_id);
          if (idx >= 0) setFocusedIndex(idx);
          setDossierRepo(repo);
        }}
        onSwitchToAll={() => {
          setStage("all");
          syncUrlParams("all", vertical);
        }}
      />

      {isLoading ? (
        <div className="panel" style={{ padding: "28px" }}>
          <Skeleton shape="table" />
        </div>
      ) : hasError ? (
        <div
          className="panel"
          style={{
            padding: "48px 24px",
            textAlign: "center",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: "12px",
          }}
        >
          <span style={{ color: "var(--accent-red)", fontSize: "13px", fontFamily: "var(--font-mono)" }}>
            ✕ Unable to load radar telemetry — the backend may be waking up.
          </span>
          <button
            type="button"
            onClick={() => {
              void refetchStage();
              if (vertical !== "all") void refetchVertical();
            }}
            className="btn-cyber btn-cyber-cyan"
            style={{ padding: "8px 18px", fontSize: "12px" }}
          >
            Retry
          </button>
        </div>
      ) : displayedRepos.length === 0 ? (
        <div
          className="panel"
          style={{
            padding: "48px 24px",
            textAlign: "center",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: "10px",
          }}
        >
          <span style={{ fontSize: "14px", fontWeight: 600, color: "var(--text-primary)" }}>
            No signals match the active filters
          </span>
          <span style={{ fontSize: "12px", color: "var(--text-muted)" }}>
            Try widening your mode to All Signals or clearing the search filter.
          </span>
          <div style={{ display: "flex", gap: "8px", marginTop: "6px" }}>
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery("")}
                className="btn-cyber btn-cyber-cyan"
                style={{ fontSize: "12px" }}
              >
                Clear search
              </button>
            )}
            {stage !== "all" && (
              <button
                type="button"
                onClick={() => {
                  setStage("all");
                  syncUrlParams("all", vertical);
                }}
                className="btn-cyber btn-cyber-cyan"
                style={{ fontSize: "12px" }}
              >
                Switch to All Signals
              </button>
            )}
          </div>
        </div>
      ) : (
        <SignalLedger
          repos={paginatedRepos}
          stage={stage}
          hoveredRepoId={hoveredRepoId}
          focusedIndex={focusedIndex}
          selectedRepoId={dossierRepo?.repo_id ?? null}
          compareIds={compareIds}
          page={page}
          totalPages={totalPages}
          pageOffset={(page - 1) * PAGE_SIZE}
          totalCount={displayedRepos.length}
          onPageChange={(nextPage) => {
            setPage(nextPage);
            setFocusedIndex(-1);
            window.scrollTo({ top: 0, behavior: "smooth" });
          }}
          onHoverRepo={setHoveredRepoId}
          onFocusIndex={setFocusedIndex}
          onOpenDossier={setDossierRepo}
          onToggleCompare={handleToggleCompare}
          onClearCompare={() => setCompareIds([])}
        />
      )}

      <SignalDossierDrawer
        repo={dossierRepo}
        currentIndex={dossierIndex}
        totalCount={paginatedRepos.length}
        isCompared={dossierRepo ? compareIds.includes(`${dossierRepo.owner}/${dossierRepo.name}`) : false}
        compareDisabled={
          dossierRepo
            ? !compareIds.includes(`${dossierRepo.owner}/${dossierRepo.name}`) && compareIds.length >= 4
            : false
        }
        onClose={() => setDossierRepo(null)}
        onStep={stepDossier}
        onToggleCompare={handleToggleCompare}
      />

      <footer
        style={{
          marginTop: "12px",
          paddingTop: "14px",
          borderTop: "1px solid var(--border)",
          display: "flex",
          alignItems: "center",
          gap: "8px",
          fontFamily: "var(--font-mono)",
          fontSize: "11px",
          color: "var(--text-muted)",
        }}
      >
        <span>Repodar · open source ·</span>
        <a
          href="https://github.com/saikumargudelly/repodar"
          target="_blank"
          rel="noopener noreferrer"
          style={{ color: "var(--text-secondary)", textDecoration: "none" }}
        >
          GitHub ↗
        </a>
        <span>·</span>
        <button
          type="button"
          onClick={() => {
            window.scrollTo({ top: 0, behavior: "smooth" });
            window.dispatchEvent(new CustomEvent("repodar:open-methodology"));
          }}
          style={{
            background: "none",
            border: "none",
            padding: 0,
            color: "var(--text-secondary)",
            fontFamily: "var(--font-mono)",
            fontSize: "11px",
            cursor: "pointer",
          }}
        >
          Methodology ↗
        </button>
      </footer>
    </div>
  );
}
