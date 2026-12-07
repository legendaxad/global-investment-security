/**
 * The BFF proxy behind /api/bff/*: browser -> Next.js (cookies) -> FastAPI (Bearer token).
 *
 *  1. state-changing requests must come from our own Origin (CSRF)       -> else 403
 *  2. only allowlisted backend paths are forwarded (never /internal)     -> else 404
 *  3. the access token from the httpOnly cookie becomes the Authorization header
 *  4. on a 401: ONE refresh (shared by concurrent requests), new cookies, ONE retry
 *  5. a rejected refresh clears every auth cookie -> 401 {code: "session_expired"}
 */
import { NextResponse, type NextRequest } from "next/server";

import { allowedBackendPath } from "./allowlist";
import { callBackend } from "./backend";
import {
  ACCESS_COOKIE,
  REFRESH_COOKIE,
  clearSessionCookies,
  setLocaleCookie,
  setSessionCookies,
  type Tokens,
} from "./cookies";
import { originAllowed } from "./csrf";
import { refreshSession } from "./refresh";

const MAX_BODY_BYTES = 64 * 1024;
const LOCALES = new Set(["en", "uz", "ko", "ru"]);

export function jsonError(status: number, code: string, detail: string): NextResponse {
  return NextResponse.json({ detail, code }, { status, headers: { "Cache-Control": "no-store" } });
}

export function sessionExpired(): NextResponse {
  const response = jsonError(401, "session_expired", "Your session has ended. Please log in again.");
  clearSessionCookies(response.cookies);
  return response;
}

async function readBody(request: NextRequest): Promise<string | undefined | null> {
  if (request.method === "GET" || request.method === "HEAD" || request.method === "DELETE") return undefined;
  const text = await request.text();
  if (text.length > MAX_BODY_BYTES) return null;
  return text === "" ? undefined : text;
}

export async function proxyToBackend(request: NextRequest, segments: readonly string[]): Promise<NextResponse> {
  const method = request.method.toUpperCase();
  if (!originAllowed(method, request.headers.get("origin"))) {
    return jsonError(403, "forbidden_origin", "Cross-site request rejected.");
  }
  const path = allowedBackendPath(method, segments);
  if (path === null) return jsonError(404, "not_found", "Not found.");

  const body = await readBody(request);
  if (body === null) return jsonError(413, "too_large", "Request body too large.");

  let access = request.cookies.get(ACCESS_COOKIE)?.value;
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value;
  if (!access && !refresh) return sessionExpired();

  let renewed: Tokens | null = null;
  const tryRefresh = async (): Promise<NextResponse | null> => {
    if (!refresh) return sessionExpired();
    const result = await refreshSession(refresh, request.headers);
    if (result.kind === "invalid") return sessionExpired();
    if (result.kind === "unavailable") return jsonError(503, "unavailable", "Service temporarily unavailable.");
    renewed = result.tokens;
    access = result.tokens.access_token;
    return null;
  };

  if (!access) {
    const failed = await tryRefresh();
    if (failed) return failed;
  }

  const call = () =>
    callBackend({ method, path, search: request.nextUrl.search, body, accessToken: access, incoming: request.headers });

  let upstream: Response;
  try {
    upstream = await call();
    if (upstream.status === 401 && renewed === null) {
      const failed = await tryRefresh();
      if (failed) return failed;
      upstream = await call(); // exactly one retry
    }
  } catch {
    return jsonError(503, "unavailable", "Service temporarily unavailable.");
  }

  const text = upstream.status === 204 ? null : await upstream.text();
  const response = new NextResponse(text, {
    status: upstream.status,
    headers: {
      "Content-Type": upstream.headers.get("content-type") ?? "application/json",
      "Cache-Control": "no-store",
      ...(upstream.headers.get("retry-after") ? { "Retry-After": upstream.headers.get("retry-after")! } : {}),
    },
  });
  if (renewed) setSessionCookies(response.cookies, renewed);
  if (path === "users/me" && upstream.ok && text) syncLocale(response, text);
  return response;
}

/** Keep the UI language cookie in step with the profile (the profile is the source of truth). */
function syncLocale(response: NextResponse, text: string): void {
  try {
    const language = (JSON.parse(text) as { language?: unknown }).language;
    if (typeof language === "string" && LOCALES.has(language)) setLocaleCookie(response.cookies, language);
  } catch {
    /* not JSON: nothing to sync */
  }
}
