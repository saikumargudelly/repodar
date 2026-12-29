import { NextRequest, NextResponse } from "next/server";

export const revalidate = 300;

const BACKEND_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/+$/, "");
const UPSTREAM_TIMEOUT_MS = 25_000;

async function fetchUpstream<T>(path: string): Promise<T | null> {
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), UPSTREAM_TIMEOUT_MS);
  try {
    const res = await fetch(`${BACKEND_URL}${path}`, {
      signal: controller.signal,
      next: { revalidate: 300 },
      headers: { Accept: "application/json" },
    });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  } finally {
    clearTimeout(timeoutId);
  }
}

export async function GET(req: NextRequest) {
  // Touch searchParams so Next.js renders on demand (avoiding baking a build-time 503),
  // while Vercel's edge CDN caches 200 responses for 300s via s-maxage=300.
  void req.nextUrl.searchParams;
  const [overview, weeklyReport, alerts, leaderboard, earlyGems, earlyNew] = await Promise.all([
    fetchUpstream<{ digest_enabled?: boolean } & Record<string, unknown>>("/dashboard/overview"),
    fetchUpstream("/reports/weekly"),
    fetchUpstream<Array<{ name?: string; owner?: string; metric_value?: number } & Record<string, unknown>>>("/dashboard/alerts?unread_only=false&limit=20"),
    fetchUpstream("/dashboard/leaderboard?period=7d&limit=10&vertical=ai_ml"),
    fetchUpstream("/dashboard/early-radar?max_stars=3000&sort_by=breakout_score&limit=10"),
    fetchUpstream("/dashboard/early-radar?sort_by=novelty_score&limit=10"),
  ]);

  const digestEnabled = overview?.digest_enabled === true;

  const allFailed =
    !overview && !weeklyReport && !alerts && !leaderboard && !earlyGems && !earlyNew;

  if (allFailed) {
    return NextResponse.json(
      {
        warmingUp: true,
        digest_enabled: false,
        overview: null,
        weeklyReport: null,
        alerts: null,
        leaderboard: null,
        earlyGems: null,
        earlyNew: null,
        fetchedAt: new Date().toISOString(),
      },
      {
        status: 503,
        headers: { "Cache-Control": "no-store" },
      }
    );
  }

  return NextResponse.json(
    {
      warmingUp: false,
      digest_enabled: digestEnabled,
      overview,
      weeklyReport,
      alerts,
      leaderboard,
      earlyGems,
      earlyNew,
      fetchedAt: new Date().toISOString(),
    },
    {
      status: 200,
      headers: {
        "Cache-Control": "public, s-maxage=300, stale-while-revalidate=600",
      },
    }
  );
}
