"use client";

import Link from "next/link";
import { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import Logo from "@/components/Logo";
import { ProfessionalLoader } from "@/components/ProfessionalLoader";

type ConfirmState = "loading" | "success" | "error";

const inflightTokens = new Map<string, Promise<{ message: string }>>();

function confirmOnce(token: string): Promise<{ message: string }> {
  const existing = inflightTokens.get(token);
  if (existing) return existing;
  const promise = api.confirmSubscription(token);
  inflightTokens.set(token, promise);
  return promise;
}

function SubscribeConfirmContent() {
  const searchParams = useSearchParams();
  const token = searchParams.get("token")?.trim() ?? "";
  const [status, setStatus] = useState<ConfirmState>(token ? "loading" : "error");
  const [message, setMessage] = useState<string>(
    token ? "" : "Missing confirmation token. Please use the link from your email."
  );
  const startedRef = useRef<string | null>(null);

  useEffect(() => {
    if (!token) {
      setStatus("error");
      setMessage("Missing confirmation token. Please use the link from your email.");
      return;
    }
    if (startedRef.current === token) return;
    startedRef.current = token;

    let cancelled = false;
    confirmOnce(token)
      .then((res) => {
        if (cancelled) return;
        setStatus("success");
        setMessage(res.message || "Subscription confirmed! You'll receive your first digest next Monday.");
      })
      .catch((err) => {
        if (cancelled) return;
        setStatus("error");
        setMessage(
          err instanceof Error
            ? err.message
            : "This confirmation link is invalid or has already been used."
        );
      });

    return () => {
      cancelled = true;
    };
  }, [token]);

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: "var(--bg-primary, #1e1d1c)",
        color: "var(--text-primary, #e6edf3)",
        fontFamily: "var(--font-sans, system-ui)",
        padding: "24px",
      }}
    >
      <div
        style={{
          width: "100%",
          maxWidth: "460px",
          background: "var(--bg-surface, #262524)",
          border: "1px solid var(--border, #31302f)",
          borderRadius: "12px",
          padding: "36px",
          textAlign: "center",
          boxShadow: "0 12px 36px rgba(0,0,0,0.45)",
        }}
      >
        <div style={{ display: "flex", justifyContent: "center", marginBottom: "20px" }}>
          <Logo size={28} showText={true} />
        </div>

        {status === "loading" && (
          <>
            <div style={{ display: "flex", justifyContent: "center", margin: "20px 0" }}>
              <ProfessionalLoader size={48} />
            </div>
            <h1 style={{ fontSize: "20px", fontWeight: 700, margin: "0 0 8px" }}>
              Confirming subscription…
            </h1>
            <p style={{ fontSize: "13px", color: "var(--text-muted, #8b949e)", margin: 0 }}>
              Verifying your confirmation token.
            </p>
          </>
        )}

        {status === "success" && (
          <>
            <div
              style={{
                width: "44px",
                height: "44px",
                borderRadius: "50%",
                background: "rgba(63, 185, 80, 0.12)",
                border: "1px solid rgba(63, 185, 80, 0.4)",
                color: "var(--accent-green, #3fb950)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                margin: "0 auto 16px",
                fontSize: "20px",
                fontWeight: 700,
              }}
            >
              ✓
            </div>
            <h1 style={{ fontSize: "22px", fontWeight: 700, margin: "0 0 10px" }}>
              Subscription Confirmed
            </h1>
            <p style={{ fontSize: "14px", color: "var(--text-secondary, #bac3cc)", lineHeight: 1.6, margin: "0 0 24px" }}>
              {message}
            </p>
            <Link
              href="/radar"
              style={{
                display: "inline-block",
                padding: "10px 20px",
                borderRadius: "6px",
                background: "linear-gradient(135deg, #d29922 0%, #b07e15 100%)",
                color: "#1e1d1c",
                fontSize: "13px",
                fontWeight: 700,
                textDecoration: "none",
              }}
            >
              Open Live Radar
            </Link>
          </>
        )}

        {status === "error" && (
          <>
            <div
              style={{
                width: "44px",
                height: "44px",
                borderRadius: "50%",
                background: "rgba(248, 81, 73, 0.12)",
                border: "1px solid rgba(248, 81, 73, 0.4)",
                color: "var(--accent-red, #f85149)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                margin: "0 auto 16px",
                fontSize: "20px",
                fontWeight: 700,
              }}
            >
              ✕
            </div>
            <h1 style={{ fontSize: "22px", fontWeight: 700, margin: "0 0 10px" }}>
              Invalid Confirmation Link
            </h1>
            <p style={{ fontSize: "14px", color: "var(--text-secondary, #bac3cc)", lineHeight: 1.6, margin: "0 0 24px" }}>
              {message}
            </p>
            <Link
              href="/radar"
              style={{
                display: "inline-block",
                padding: "10px 20px",
                borderRadius: "6px",
                background: "linear-gradient(135deg, #d29922 0%, #b07e15 100%)",
                color: "#1e1d1c",
                fontSize: "13px",
                fontWeight: 700,
                textDecoration: "none",
              }}
            >
              Open Live Radar
            </Link>
          </>
        )}
      </div>
    </div>
  );
}

export default function SubscribeConfirmPage() {
  return (
    <Suspense
      fallback={
        <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", background: "var(--bg-primary, #1e1d1c)" }}>
          <ProfessionalLoader size={48} />
        </div>
      }
    >
      <SubscribeConfirmContent />
    </Suspense>
  );
}
