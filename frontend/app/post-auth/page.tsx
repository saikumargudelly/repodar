"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useAuthSession } from "@/lib/useAuthSession";
import { api } from "@/lib/api";
import { ProfessionalLoader } from "@/components/ProfessionalLoader";

type SetupStage = "auth" | "keys" | "complete";

function getSafeRedirectUrl(raw: string | null): string {
  if (!raw) return "/radar";
  if (raw.startsWith("/") && !raw.startsWith("//") && !raw.startsWith("/onboarding")) {
    return raw;
  }
  return "/radar";
}

function PostAuthContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { isLoaded, userId, isSignedIn, token, isReady } = useAuthSession();
  const started = useRef(false);
  const [stage, setStage] = useState<SetupStage>("auth");

  const targetUrl = getSafeRedirectUrl(searchParams.get("redirect_url"));

  useEffect(() => {
    if (!isLoaded || started.current) return;
    if (!isSignedIn || !userId) {
      router.replace("/sign-in");
      return;
    }
    if (!isReady || !token) return;
    started.current = true;

    (async () => {
      try {
        setStage("keys");
        try {
          await api.ensureApiKey(token);
        } catch (error) {
          console.warn("Unable to ensure default API key:", error);
        }
      } finally {
        setStage("complete");
        router.replace(targetUrl);
      }
    })();
  }, [isLoaded, isSignedIn, isReady, token, router, userId, targetUrl]);

  return (
    <div style={{
      minHeight: "100vh",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      background: "var(--bg-primary, #1e1d1c)",
      color: "var(--text-primary, #e6edf3)",
      fontFamily: "var(--font-sans, system-ui)",
      padding: "24px",
    }}>
      <div style={{
        width: "100%",
        maxWidth: "420px",
        background: "var(--bg-surface, #262524)",
        border: "1px solid var(--border, #31302f)",
        borderRadius: "var(--card-radius, 10px)",
        padding: "32px",
        textAlign: "center",
        boxShadow: "0 8px 32px rgba(0,0,0,0.4)",
      }}>
        <div style={{ marginBottom: "24px" }}>
          <ProfessionalLoader size={60} />
        </div>

        <h2 style={{ fontSize: "20px", fontWeight: 700, margin: "0 0 16px", letterSpacing: "-0.01em", color: "var(--text-primary)" }}>
          Finalizing Workspace
        </h2>

        <div style={{
          background: "var(--bg-elevated, #2e2d2c)",
          border: "1px solid var(--border, #31302f)",
          borderRadius: "8px",
          padding: "12px 16px",
          textAlign: "left",
          fontFamily: "var(--font-mono, monospace)",
          fontSize: "11px",
          color: "var(--text-muted, #8b949e)",
          lineHeight: "1.7",
        }}>
          <div style={{ color: stage !== "auth" ? "var(--accent-green, #3fb950)" : "var(--text-primary)" }}>
            {stage !== "auth" ? "✔" : "⚡"} Session credentials verified
          </div>

          {stage !== "auth" && (
            <div style={{ color: stage === "complete" ? "var(--accent-green, #3fb950)" : "var(--text-primary)", display: "flex", alignItems: "center", gap: "6px" }}>
              <span>{stage === "complete" ? "✔" : "⚡"} Workspace ready</span>
              {stage === "keys" && <span className="terminal-cursor" />}
            </div>
          )}

          {stage === "complete" && (
            <div style={{ color: "var(--accent-green, #3fb950)", display: "flex", alignItems: "center", gap: "6px" }}>
              <span>⚡ Redirecting to {targetUrl}</span>
              <span className="terminal-cursor" />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export default function PostAuthPage() {
  return (
    <Suspense
      fallback={
        <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "var(--bg-primary, #1e1d1c)" }}>
          <ProfessionalLoader size={50} />
        </div>
      }
    >
      <PostAuthContent />
    </Suspense>
  );
}
