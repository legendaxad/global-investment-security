/**
 * Runs before every page (Next.js 16 "proxy", formerly middleware.ts):
 *  - logged-out visitors of app pages go to /login?next=<path> (validated, relative only);
 *    an expired access cookie with a live session goes through /api/auth/refresh first
 *  - /admin and /admin/*: only for the superadmin (asked of the backend). Anyone else gets the
 *    site's normal 404 page, exactly as for a path that doesn't exist: no redirect to /login
 *  - a fresh CSP nonce per request (no unsafe-eval in production), HSTS in production
 */
import { NextResponse, type NextRequest } from "next/server";

import { gate } from "./lib/auth-gate";
import { buildCsp } from "./lib/csp";
import { isAdminPath, isSuperadmin } from "./lib/server/admin-gate";

const ACCESS_COOKIE = "gis_at";
const SESSION_COOKIE = "gis_sess";
// No page lives here, so rendering it gives the app's not-found page with status 404.
export const NOT_FOUND_PATH = "/__not-found";

export function proxy(request: NextRequest): NextResponse | Promise<NextResponse> {
  const { pathname, search } = request.nextUrl;
  const access = request.cookies.get(ACCESS_COOKIE)?.value;
  const target = gate({
    pathname,
    search,
    hasAccess: Boolean(access),
    hasSession: Boolean(request.cookies.get(SESSION_COOKIE)?.value),
  });
  if (target) {
    return NextResponse.redirect(new URL(target, request.url), 307);
  }
  if (isAdminPath(pathname)) {
    return isSuperadmin(access, request.headers).then((ok) => respond(request, !ok));
  }
  return respond(request, false);
}

function respond(request: NextRequest, notFound: boolean): NextResponse {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const secure = process.env["COOKIE_SECURE"] === "true";
  const turnstile = Boolean(process.env["TURNSTILE_SITE_KEY"]);
  const csp = buildCsp(nonce, { dev: process.env.NODE_ENV === "development", secure, turnstile });

  const requestHeaders = new Headers(request.headers);
  requestHeaders.set("x-nonce", nonce);
  requestHeaders.set("Content-Security-Policy", csp);
  const response = notFound
    ? NextResponse.rewrite(new URL(NOT_FOUND_PATH, request.url), { request: { headers: requestHeaders } })
    : NextResponse.next({ request: { headers: requestHeaders } });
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
