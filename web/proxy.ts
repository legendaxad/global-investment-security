/**
 * Runs before every page (Next.js 16 "proxy", formerly middleware.ts):
 *  - logged-out visitors of app pages go to /login?next=<path> (validated, relative only);
 *    an expired access cookie with a live session goes through /api/auth/refresh first
 *  - a fresh CSP nonce per request (no unsafe-eval in production), HSTS in production
 */
import { NextResponse, type NextRequest } from "next/server";

import { gate } from "./lib/auth-gate";
import { buildCsp } from "./lib/csp";

const ACCESS_COOKIE = "gis_at";
const SESSION_COOKIE = "gis_sess";

export function proxy(request: NextRequest): NextResponse {
  const { pathname, search } = request.nextUrl;
  const target = gate({
    pathname,
    search,
    hasAccess: Boolean(request.cookies.get(ACCESS_COOKIE)?.value),
    hasSession: Boolean(request.cookies.get(SESSION_COOKIE)?.value),
  });
  if (target) {
    return NextResponse.redirect(new URL(target, request.url), 307);
  }

  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const secure = process.env["COOKIE_SECURE"] === "true";
  const csp = buildCsp(nonce, { dev: process.env.NODE_ENV === "development", secure });

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  response.headers.set("Content-Security-Policy", csp);
  if (secure) response.headers.set("Strict-Transport-Security", "max-age=63072000; includeSubDomains");
  return response;
}

export const config = {
  matcher: [
    {
      source: "/((?!api/|_next/static|_next/image|favicon.ico|robots.txt).*)",
    },
  ],
};
