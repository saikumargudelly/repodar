import { ImageResponse } from "next/og";
import { NextRequest } from "next/server";
import type { RadarRepo } from "@/lib/api";
import { computeBreakoutRaceLayout, RaceStage } from "@/lib/breakoutRaceMath";
import { formatVelocity, formatVerticalLabel } from "@/lib/formatters";
import { STAGE_LABEL } from "@/lib/radarConstants";

export const runtime = "edge";

function getAbsoluteApiUrl(): string {
  const raw = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").trim().replace(/\/+$/, "");
  if (raw.startsWith("http://") || raw.startsWith("https://")) {
    return raw;
  }
  return "http://localhost:8000";
}

async function fetchRadarForOg(stage: RaceStage, vertical: string): Promise<RadarRepo[]> {
  const apiUrl = getAbsoluteApiUrl();
  const qs = new URLSearchParams({
    stage,
    sort_by: "breakout_score",
    sort_dir: "desc",
    limit: "100",
  });
  if (vertical && vertical !== "all") {
    qs.set("vertical", vertical);
  }
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 4500);
  try {
    const res = await fetch(`${apiUrl}/dashboard/radar?${qs}`, {
      cache: "no-store",
      signal: controller.signal,
    });
    if (res.ok) {
      return (await res.json()) as RadarRepo[];
    }
  } catch {
    // Graceful fallback to empty array
  } finally {
    clearTimeout(timeoutId);
  }
  return [];
}

export async function GET(req: NextRequest) {
  const { searchParams } = req.nextUrl;
  const rawStage = searchParams.get("stage");
  const stage: RaceStage =
    rawStage === "early" || rawStage === "breakout" || rawStage === "all" ? rawStage : "early";
  const vertical = searchParams.get("vertical") || "all";

  const repos = await fetchRadarForOg(stage, vertical);

  const svgW = 1072;
  const svgH = 380;
  const margin = { top: 20, right: 220, bottom: 32, left: 48 };
  const layout = computeBreakoutRaceLayout({
    repos,
    stage,
    width: svgW,
    height: svgH,
    margin,
    maxLines: 8,
    minLabelGap: 18,
  });

  const todayStr = new Date().toISOString().slice(0, 10);
  const verticalLabel = vertical === "all" ? "All Verticals" : formatVerticalLabel(vertical);

  return new ImageResponse(
    (
      <div
        style={{
          width: "1200px",
          height: "630px",
          background: "#1e1d1c",
          color: "#e6edf3",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "44px 64px",
          fontFamily: "sans-serif",
        }}
      >
        {/* Header */}
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
            <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
              <span style={{ fontSize: "13px", fontFamily: "monospace", color: "#8b949e", letterSpacing: "0.08em" }}>
                REPODAR · 7-DAY BREAKOUT RACE
              </span>
              <span
                style={{
                  fontSize: "12px",
                  fontFamily: "monospace",
                  color: "#e6edf3",
                  background: "#262524",
                  border: "1px solid #31302f",
                  borderRadius: "4px",
                  padding: "2px 8px",
                }}
              >
                {STAGE_LABEL[stage]} · {verticalLabel}
              </span>
            </div>
            <div style={{ fontSize: "34px", fontWeight: 700, letterSpacing: "-0.02em", color: "#e6edf3" }}>
              Repos accelerating before they hit Trending.
            </div>
          </div>
          <span style={{ fontSize: "13px", fontFamily: "monospace", color: "#8b949e" }}>{todayStr}</span>
        </div>

        {/* SVG Chart + HTML label overlays (Satori does not support SVG <text>) */}
        <div style={{ display: "flex", width: "1072px", height: "380px", position: "relative" }}>
          <svg width={svgW} height={svgH} viewBox={`0 0 ${svgW} ${svgH}`}>
            {layout.yTicks.map((t) => (
              <line
                key={`tick-${t.value}`}
                x1={margin.left}
                y1={t.y}
                x2={svgW - margin.right}
                y2={t.y}
                stroke="#31302f"
                strokeWidth={1}
              />
            ))}

            {layout.trendingZoneY !== null && (
              <line
                x1={margin.left}
                y1={layout.trendingZoneY}
                x2={svgW - margin.right}
                y2={layout.trendingZoneY}
                stroke="#52525b"
                strokeWidth={1}
                strokeDasharray="4 4"
              />
            )}

            {layout.series.map((s) => {
              const isTop = s.rank === 1;
              const stroke = isTop ? "#ffffff" : s.rank <= 3 ? "#a1a1aa" : "#71717a";
              const strokeWidth = isTop ? 2.5 : 1.5;
              const labelX = svgW - margin.right + 12;
              return (
                <g key={s.repo.repo_id}>
                  <path d={s.path} fill="none" stroke={stroke} strokeWidth={strokeWidth} strokeLinecap="round" />
                  <circle cx={s.endX} cy={s.endY} r={isTop ? 4 : 2.5} fill={stroke} />
                  <line
                    x1={s.endX}
                    y1={s.endY}
                    x2={labelX - 4}
                    y2={s.labelY}
                    stroke="#3f3f46"
                    strokeWidth={1}
                  />
                </g>
              );
            })}
          </svg>

          {layout.yTicks.map((t) => (
            <div
              key={`tick-lbl-${t.value}`}
              style={{
                position: "absolute",
                left: 0,
                width: `${margin.left - 10}px`,
                top: `${t.y - 7}px`,
                display: "flex",
                justifyContent: "flex-end",
                color: "#8b949e",
                fontSize: "12px",
                fontFamily: "monospace",
              }}
            >
              {t.label}
            </div>
          ))}

          {layout.series.map((s) => {
            const isTop = s.rank === 1;
            const labelX = svgW - margin.right + 12;
            return (
              <div
                key={`series-lbl-${s.repo.repo_id}`}
                style={{
                  position: "absolute",
                  left: `${labelX}px`,
                  top: `${s.labelY - 8}px`,
                  display: "flex",
                  alignItems: "center",
                  color: isTop ? "#ffffff" : "#bac3cc",
                  fontSize: "13px",
                  fontFamily: "monospace",
                  fontWeight: isTop ? 700 : 500,
                  whiteSpace: "nowrap",
                }}
              >
                {`${s.repo.name} ${formatVelocity(s.velocity7d)}`}
              </div>
            );
          })}

          <div
            style={{
              position: "absolute",
              left: `${margin.left}px`,
              top: `${svgH - 18}px`,
              display: "flex",
              color: "#8b949e",
              fontSize: "12px",
              fontFamily: "monospace",
            }}
          >
            7d ago
          </div>
          <div
            style={{
              position: "absolute",
              right: `${margin.right}px`,
              top: `${svgH - 18}px`,
              display: "flex",
              color: "#8b949e",
              fontSize: "12px",
              fontFamily: "monospace",
            }}
          >
            Today
          </div>
        </div>

        {/* Footer */}
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            borderTop: "1px solid #31302f",
            paddingTop: "14px",
            fontSize: "13px",
            fontFamily: "monospace",
            color: "#8b949e",
          }}
        >
          <span>Fastest accelerating · last 7 days</span>
          <span>repodar.vercel.app/radar</span>
        </div>
      </div>
    ),
    { width: 1200, height: 630 }
  );
}
