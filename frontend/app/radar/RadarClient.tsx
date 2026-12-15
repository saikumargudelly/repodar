"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type RadarRepo } from "@/lib/api";
import {
  computeVerticalCounts,
  type RadarStage,
  repoMatchesVertical,
} from "@/lib/radarConstants";
import { getDailyVelocity, type RadarViewMode } from "@/lib/radarAdapter";
import { RadarTopBar } from "@/components/radar/RadarTopBar";
import { HeroSpotlightStrip } from "@/components/radar/HeroSpotlightStrip";
import { RadarFilterRow } from "@/components/radar/RadarFilterRow";
import { MomentumMap } from "@/components/radar/MomentumMap";
import { RadarCardsGrid } from "@/components/radar/RadarCardsGrid";
import { RadarTableView } from "@/components/radar/RadarTableView";
import { SignalInspector } from "@/components/radar/SignalInspector";
import "./radar.css";

function getInitialStage(): RadarStage {
  if (typeof window === "undefined") return "all";
  const s = new URLSearchParams(window.location.search).get("stage");
  return s === "early" || s === "breakout" || s === "all" ? s : "all";
}

function getInitialVertical(): string {
  if (typeof window === "undefined") return "all";
  return new URLSearchParams(window.location.search).get("vertical") || "all";
}

export default function RadarClient() {
  const { getToken, userId } = useAuth();
  const queryClient = useQueryClient();
  const searchInputRef = useRef<HTMLInputElement>(null);

  const [stage, setStage] = useState<RadarStage>(getInitialStage);
  const [vertical, setVertical] = useState<string>(getInitialVertical);
  const [view, setView] = useState<RadarViewMode>("map");
  const [searchQuery, setSearchQuery] = useState("");

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [isDrawerViewport, setIsDrawerViewport] = useState(false);
  const [localSavedIds, setLocalSavedIds] = useState<Set<string>>(() => new Set());
  const [watchlistBusy, setWatchlistBusy] = useState(false);

  useEffect(() => {
    const checkViewport = () => {
      const narrow = window.innerWidth < 1120;
      setIsDrawerViewport(narrow);
      if (!narrow) setDrawerOpen(false);
    };
    checkViewport();
    window.addEventListener("resize", checkViewport);
    return () => window.removeEventListener("resize", checkViewport);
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

  const handleStageChange = useCallback(
    (nextStage: RadarStage) => {
      setStage(nextStage);
      syncUrlParams(nextStage, vertical);
    },
    [syncUrlParams, vertical]
  );

  const handleVerticalChange = useCallback(
    (nextVertical: string) => {
      setVertical(nextVertical);
      syncUrlParams(stage, nextVertical);
    },
    [stage, syncUrlParams]
  );

  const {
    data: stageRows,
    isLoading: stageLoading,
    error: stageError,
    refetch: refetchStage,
  } = useQuery({
    queryKey: ["radar-v2", stage],
    queryFn: () => api.getRadar(false, undefined, undefined, "star_velocity_7d", "desc", 150, stage),
    staleTime: 5 * 60 * 1000,
  });

  const { data: watchlistItems } = useQuery({
    queryKey: ["radar-watchlist", userId],
    queryFn: async () => {
      const token = await getToken();
      if (!token) return [];
      return api.getWatchlist(token);
    },
    enabled: Boolean(userId),
    staleTime: 60 * 1000,
  });

  const watchlistByRepoId = useMemo(() => {
    const map = new Map<string, string>();
    for (const item of watchlistItems ?? []) {
      map.set(item.repo_id, item.id);
    }
    return map;
  }, [watchlistItems]);

  const verticalCounts = useMemo(
    () => computeVerticalCounts(stageRows ?? []),
    [stageRows]
  );

  const filteredRepos = useMemo(() => {
    const base =
      vertical === "all"
        ? (stageRows ?? [])
        : (stageRows ?? []).filter((r) => repoMatchesVertical(r, vertical));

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

    return [...searched].sort((a, b) => getDailyVelocity(b) - getDailyVelocity(a));
  }, [stageRows, vertical, searchQuery]);

  const selectedRepo = useMemo(() => {
    if (!selectedId || filteredRepos.length === 0) return null;
    return filteredRepos.find((r) => r.repo_id === selectedId) ?? null;
  }, [filteredRepos, selectedId]);

  const handleCloseInspector = useCallback(() => {
    setSelectedId(null);
    setDrawerOpen(false);
  }, []);

  const handleSelectRepo = useCallback(
    (repo: RadarRepo) => {
      setSelectedId(repo.repo_id);
      if (isDrawerViewport) {
        setDrawerOpen(true);
      }
    },
    [isDrawerViewport]
  );

  const handleToggleWatchlist = useCallback(
    async (repo: RadarRepo) => {
      if (!userId) {
        setLocalSavedIds((prev) => {
          const next = new Set(prev);
          if (next.has(repo.repo_id)) next.delete(repo.repo_id);
          else next.add(repo.repo_id);
          return next;
        });
        return;
      }

      setWatchlistBusy(true);
      try {
        const token = await getToken();
        if (!token) return;
        const existingId = watchlistByRepoId.get(repo.repo_id);
        if (existingId) {
          await api.removeFromWatchlist(token, existingId);
        } else {
          await api.addToWatchlist(token, { repo_id: repo.repo_id });
        }
        await queryClient.invalidateQueries({ queryKey: ["radar-watchlist", userId] });
      } finally {
        setWatchlistBusy(false);
      }
    },
    [getToken, queryClient, userId, watchlistByRepoId]
  );

  // Keyboard shortcuts: / focuses search, j/k steps repos, Esc blurs search or closes drawer
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const inInput =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.isContentEditable;

      if (e.key === "Escape") {
        if (inInput && target === searchInputRef.current) {
          searchInputRef.current?.blur();
          return;
        }
        if (drawerOpen || selectedId) {
          handleCloseInspector();
        }
        return;
      }

      if (inInput) return;

      if (e.key === "/") {
        e.preventDefault();
        searchInputRef.current?.focus();
        return;
      }

      if (e.key === "j" || e.key === "k") {
        if (filteredRepos.length === 0) return;
        e.preventDefault();
        const currIdx = selectedRepo
          ? filteredRepos.findIndex((r) => r.repo_id === selectedRepo.repo_id)
          : -1;
        const delta = e.key === "j" ? 1 : -1;
        const nextIdx =
          currIdx === -1
            ? 0
            : (currIdx + delta + filteredRepos.length) % filteredRepos.length;
        setSelectedId(filteredRepos[nextIdx].repo_id);
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [drawerOpen, filteredRepos, handleCloseInspector, selectedId, selectedRepo]);

  const isLoading = stageLoading;
  const error = stageError;
  const isWatchlisted = selectedRepo
    ? userId
      ? watchlistByRepoId.has(selectedRepo.repo_id)
      : localSavedIds.has(selectedRepo.repo_id)
    : false;

  return (
    <div className="radar-page">
      <div className={`radar-shell ${selectedRepo ? "has-inspector" : ""}`}>
        <div className="radar-main">
          <RadarTopBar
            stage={stage}
            onStageChange={handleStageChange}
            view={view}
            onViewChange={setView}
            searchQuery={searchQuery}
            onSearchChange={setSearchQuery}
            searchInputRef={searchInputRef}
          />

          <HeroSpotlightStrip
            repos={stageRows ?? []}
            selectedId={selectedRepo?.repo_id ?? null}
            onSelect={handleSelectRepo}
            isLoading={stageLoading}
          />

          <RadarFilterRow
            vertical={vertical}
            onVerticalChange={handleVerticalChange}
            counts={verticalCounts}
          />

          <div className="radar-stage-container">
            {error ? (
              <div
                style={{
                  padding: "32px",
                  textAlign: "center",
                  color: "var(--muted)",
                  border: "1px dashed var(--border)",
                  borderRadius: "10px",
                  display: "flex",
                  flexDirection: "column",
                  gap: "10px",
                  alignItems: "center",
                }}
              >
                <span>Failed to load Breakout Radar signals.</span>
                <button
                  type="button"
                  onClick={() => {
                    void refetchStage();
                  }}
                  style={{
                    background: "var(--surface-2)",
                    border: "1px solid var(--border-hi)",
                    color: "var(--text)",
                    padding: "6px 12px",
                    borderRadius: "6px",
                    fontSize: "12px",
                    cursor: "pointer",
                  }}
                >
                  Retry
                </button>
              </div>
            ) : !isLoading && filteredRepos.length === 0 ? (
              <div
                style={{
                  padding: "40px",
                  textAlign: "center",
                  color: "var(--muted)",
                  border: "1px dashed var(--border)",
                  borderRadius: "10px",
                }}
              >
                No repositories match your current filter.
              </div>
            ) : view === "map" ? (
              <MomentumMap
                repos={filteredRepos}
                selectedId={selectedRepo?.repo_id ?? null}
                onSelect={handleSelectRepo}
                isLoading={isLoading}
              />
            ) : view === "cards" ? (
              <RadarCardsGrid
                repos={filteredRepos}
                selectedId={selectedRepo?.repo_id ?? null}
                onSelect={handleSelectRepo}
              />
            ) : (
              <RadarTableView
                repos={filteredRepos}
                selectedId={selectedRepo?.repo_id ?? null}
                onSelect={handleSelectRepo}
              />
            )}
          </div>
        </div>

        <SignalInspector
          repo={selectedRepo}
          isLoading={false}
          isWatchlisted={isWatchlisted}
          watchlistBusy={watchlistBusy}
          onToggleWatchlist={handleToggleWatchlist}
          isDrawerViewport={isDrawerViewport}
          drawerOpen={drawerOpen}
          onCloseDrawer={handleCloseInspector}
        />
      </div>
    </div>
  );
}
