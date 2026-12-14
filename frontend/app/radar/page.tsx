import type { Metadata } from "next";
import RadarClient from "./RadarClient";

type RadarPageProps = {
  searchParams: Promise<{ stage?: string; vertical?: string }>;
};

export async function generateMetadata({ searchParams }: RadarPageProps): Promise<Metadata> {
  const params = await searchParams;
  const stage = params.stage === "breakout" || params.stage === "all" ? params.stage : "early";
  const vertical = params.vertical ?? "all";
  const ogUrl = `/api/og/radar?stage=${encodeURIComponent(stage)}&vertical=${encodeURIComponent(vertical)}`;

  return {
    title: "Breakout Radar",
    description: "Repos accelerating before they hit Trending — 7-day star velocity, acceleration, and sustainability health.",
    openGraph: {
      title: "Repodar — Breakout Radar",
      description: "Repos accelerating before they hit Trending.",
      images: [{ url: ogUrl, width: 1200, height: 630, alt: "Repodar 7-Day Breakout Race" }],
    },
    twitter: {
      card: "summary_large_image",
      title: "Repodar — Breakout Radar",
      description: "Repos accelerating before they hit Trending.",
      images: [ogUrl],
    },
  };
}

export default function RadarPage() {
  return <RadarClient />;
}
