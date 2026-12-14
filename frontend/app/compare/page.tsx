import type { Metadata } from "next";
import CompareClient from "./CompareClient";

const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL ?? "https://repodar.vercel.app").replace(/\/$/, "");

interface Props {
  searchParams: Promise<{ repos?: string; ids?: string }>;
}

export async function generateMetadata({ searchParams }: Props): Promise<Metadata> {
  const sp = await searchParams;
  const raw = sp.repos ?? sp.ids ?? "";
  const repoIds = raw
    .split(",")
    .map((s) => s.trim())
    .filter((s) => /^[^/\s]+\/[^/\s]+$/.test(s))
    .slice(0, 4);

  const ogQuery = repoIds.length > 0
    ? `?${repoIds.map((id) => `id=${encodeURIComponent(id)}`).join("&")}`
    : "";
  const ogImageUrl = `${SITE_URL}/api/og/compare${ogQuery}`;
  const title = repoIds.length >= 2
    ? `${repoIds.join(" vs ")} — Repo Comparison`
    : "Repo Comparison | Repodar";
  const description = repoIds.length >= 2
    ? `Side-by-side star velocity, acceleration, and sustainability comparison for ${repoIds.join(", ")}.`
    : "Compare GitHub repositories side-by-side on star velocity, acceleration, and maintenance health.";

  return {
    title,
    description,
    openGraph: {
      title,
      description,
      url: `${SITE_URL}/compare${repoIds.length > 0 ? `?repos=${encodeURIComponent(repoIds.join(","))}` : ""}`,
      images: [{ url: ogImageUrl, width: 1200, height: 630, alt: title }],
    },
    twitter: {
      card: "summary_large_image",
      title,
      description,
      images: [ogImageUrl],
    },
  };
}

export default function ComparePage() {
  return <CompareClient />;
}
