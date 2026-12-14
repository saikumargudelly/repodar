import { ImageResponse } from "next/og";
import { NextRequest } from "next/server";

export const runtime = "edge";

function getAbsoluteApiUrl(): string {
  const raw = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").trim().replace(/\/+$/, "");
  if (raw.startsWith("http://") || raw.startsWith("https://")) {
    return raw;
  }
  return "http://localhost:8000";
}

async function fetchRepoForCompare(apiUrl: string, id: string) {
  const [owner, name] = id.split("/", 2);
  if (!owner || !name) return null;

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 4000);
  try {
    const res = await fetch(
      `${apiUrl}/repos/${encodeURIComponent(owner)}/${encodeURIComponent(name)}`,
      { cache: "no-store", signal: controller.signal }
    );
    if (res.ok) return await res.json();
  } catch {
    // fall back to basic owner/name card
  } finally {
    clearTimeout(timeoutId);
  }
  return { owner, name };
}

export async function GET(req: NextRequest) {
  const { searchParams } = req.nextUrl;
  const rawIds = [
    ...searchParams.getAll("id"),
    ...(searchParams.get("ids")?.split(",") ?? []),
  ]
    .map((s) => s.trim())
    .filter((s) => s.includes("/"));

  const uniqueIds = Array.from(new Set(rawIds)).slice(0, 4);
  const apiUrl = getAbsoluteApiUrl();

  const fetched = await Promise.all(uniqueIds.map((id) => fetchRepoForCompare(apiUrl, id)));
  const repos = fetched.filter((r): r is NonNullable<typeof r> => Boolean(r));

  return new ImageResponse(
    (
      <div
        style={{
          width: "1200px",
          height: "630px",
          background: "#0a0a0f",
          display: "flex",
          flexDirection: "column",
          padding: "56px 72px",
          fontFamily: "monospace",
          position: "relative",
        }}
      >
        <div style={{ position: "absolute", top: 0, left: 0, right: 0, height: "3px", background: "#8b5cf6", display: "flex" }} />

        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "40px" }}>
          <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            <span style={{ color: "#06b6d4", fontSize: "13px", letterSpacing: "0.2em" }}>REPODAR</span>
            <span style={{ color: "#e2e8f0", fontSize: "42px", fontWeight: 800, letterSpacing: "-0.02em", display: "flex" }}>
              REPO COMPARISON
            </span>
          </div>
          <span style={{ color: "#64748b", fontSize: "12px", letterSpacing: "0.1em" }}>repodar.vercel.app/compare</span>
        </div>

        <div
          style={{
            display: "flex",
            gap: "16px",
            flex: 1,
          }}
        >
          {repos.length > 0 ? (
            repos.map((repo: any, i: number) => (
              <div
                key={i}
                style={{
                  flex: 1,
                  background: "#0f0f1a",
                  border: "1px solid #1e1e2e",
                  borderRadius: "8px",
                  padding: "24px",
                  display: "flex",
                  flexDirection: "column",
                  gap: "12px",
                }}
              >
                <div style={{ color: "#06b6d4", fontSize: "18px", fontWeight: 700, display: "flex" }}>
                  {`${repo.owner}/${repo.name}`}
                </div>
                {repo.category ? (
                  <div style={{ color: "#64748b", fontSize: "12px", letterSpacing: "0.08em", display: "flex" }}>
                    {repo.category}
                  </div>
                ) : null}
                <div style={{ marginTop: "auto", display: "flex", flexDirection: "column", gap: "6px" }}>
                  {typeof repo.trend_score === "number" && Number.isFinite(repo.trend_score) ? (
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span style={{ color: "#64748b", fontSize: "11px", display: "flex" }}>TREND</span>
                      <span style={{ color: "#f59e0b", fontSize: "20px", fontWeight: 700, display: "flex" }}>
                        {repo.trend_score.toFixed(3)}
                      </span>
                    </div>
                  ) : null}
                  {typeof repo.stars === "number" && Number.isFinite(repo.stars) ? (
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                      <span style={{ color: "#64748b", fontSize: "11px", display: "flex" }}>STARS</span>
                      <span style={{ color: "#e2e8f0", fontSize: "18px", fontWeight: 600, display: "flex" }}>
                        {repo.stars.toLocaleString()}
                      </span>
                    </div>
                  ) : null}
                </div>
              </div>
            ))
          ) : (
            <div
              style={{
                flex: 1,
                background: "#0f0f1a",
                border: "1px solid #1e1e2e",
                borderRadius: "8px",
                padding: "40px",
                display: "flex",
                flexDirection: "column",
                justifyContent: "center",
                gap: "12px",
              }}
            >
              <div style={{ color: "#e2e8f0", fontSize: "28px", fontWeight: 700, display: "flex" }}>
                Side-by-Side GitHub Repository Intelligence
              </div>
              <div style={{ color: "#64748b", fontSize: "18px", display: "flex" }}>
                Compare star velocity, acceleration, and sustainability health across open-source projects.
              </div>
            </div>
          )}
        </div>
      </div>
    ),
    { width: 1200, height: 630 }
  );
}
