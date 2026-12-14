import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";
import { NextFetchEvent, NextRequest, NextResponse } from "next/server";

const isPublicRoute = createRouteMatcher([
  "/",
  "/landing(.*)",
  "/api/og(.*)",
  "/api/public-snapshot(.*)",
  "/sign-in(.*)",
  "/sign-up(.*)",
  "/sso-callback(.*)",
  "/overview(.*)",
  "/radar(.*)",
  "/early-radar(.*)",
  "/orgs(.*)",
  "/subscribe/confirm(.*)",
  "/repo(.*)",
  "/leaderboard(.*)",
  "/explore(.*)",
  "/compare(.*)",
  "/weekly(.*)",
  "/topics(.*)",
  "/search(.*)",
  "/docs(.*)",
  "/changelog(.*)",
  "/privacy(.*)",
  "/terms(.*)",
]);

const handler = clerkMiddleware(async (auth, request) => {
  const { userId } = await auth();

  // If user is authenticated and hits the root path, redirect immediately to the radar dashboard
  if (userId && request.nextUrl.pathname === "/") {
    return NextResponse.redirect(new URL("/radar", request.url));
  }

  if (!isPublicRoute(request)) {
    await auth.protect();
  }
});

export default function middleware(request: NextRequest, event: NextFetchEvent) {
  const { pathname } = request.nextUrl;
  // Bypass Clerk middleware for public OG image and snapshot API routes (and when Clerk key is unconfigured locally)
  if (
    pathname.startsWith("/api/og") ||
    pathname.startsWith("/api/public-snapshot") ||
    !process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY
  ) {
    return NextResponse.next();
  }
  return handler(request, event);
}

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
  ],
};
