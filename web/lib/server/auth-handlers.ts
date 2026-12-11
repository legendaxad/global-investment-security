/**
 * Route handlers that deal with tokens. Tokens go straight from the backend response into
 * httpOnly cookies; the JSON the browser receives never contains one.
 */
import { NextResponse, type NextRequest } from "next/server";

import { jsonError } from "./bff";
import { callBackend } from "./backend";
import { siteOrigin } from "./config";
import {
  MFA_COOKIE,
  REFRESH_COOKIE,
  SESSION_COOKIE,
  clearMfaCookie,
  clearSessionCookies,
  setLocaleCookie,
  setMfaCookie,
  setSessionCookies,
  type Tokens,
} from "./cookies";
import { originAllowed } from "./csrf";
import { refreshSession } from "./refresh";
import { safeNext } from "../safe-next";

const MAX_BODY = 8 * 1024;
const LOCALES = new Set(["en", "uz", "ko", "ru"]);

async function guardedBody(request: NextRequest): Promise<string | NextResponse> {
  if (!originAllowed(request.method, request.headers.get("origin"))) {
    return jsonError(403, "forbidden_origin", "Cross-site request rejected.");
  }
  const text = await request.text();
  if (text.length > MAX_BODY) return jsonError(413, "too_large", "Request body too large.");
  return text;
}

async function passThrough(upstream: Response): Promise<NextResponse> {
  const text = upstream.status === 204 ? null : await upstream.text();
  return new NextResponse(text, {
    status: upstream.status,
    headers: {
      "Content-Type": upstream.headers.get("content-type") ?? "application/json",
      "Cache-Control": "no-store",
      ...(upstream.headers.get("retry-after") ? { "Retry-After": upstream.headers.get("retry-after")! } : {}),
    },
  });
}

async function unavailable(): Promise<NextResponse> {
  return jsonError(503, "unavailable", "Service temporarily unavailable.");
}

/** Tokens -> cookies, plus the UI language from the profile. Returns {ok, language}. */
async function startSession(tokens: Tokens, request: NextRequest): Promise<NextResponse> {
  let language: string | null = null;
  try {
    const me = await callBackend({ method: "GET", path: "users/me", accessToken: tokens.access_token, incoming: request.headers });
    if (me.ok) {
      const lang = ((await me.json()) as { language?: string }).language;
      if (lang && LOCALES.has(lang)) language = lang;
    }
  } catch {
    /* the session still works; the language just isn't synced yet */
  }
  const response = NextResponse.json({ ok: true, language }, { headers: { "Cache-Control": "no-store" } });
  setSessionCookies(response.cookies, tokens);
  clearMfaCookie(response.cookies);
  if (language) setLocaleCookie(response.cookies, language);
  return response;
}

export async function login(request: NextRequest): Promise<NextResponse> {
  const body = await guardedBody(request);
  if (typeof body !== "string") return body;
  let upstream: Response;
  try {
    upstream = await callBackend({ method: "POST", path: "auth/login", body, incoming: request.headers });
  } catch {
    return unavailable();
  }
  if (!upstream.ok) return passThrough(upstream);
  const data = (await upstream.json()) as Partial<Tokens> & { mfa_required?: boolean; mfa_token?: string; expires_in?: number };
  if (data.mfa_required && data.mfa_token) {
    const response = NextResponse.json({ mfa_required: true }, { headers: { "Cache-Control": "no-store" } });
    setMfaCookie(response.cookies, data.mfa_token, data.expires_in ?? 300);
    return response;
  }
  if (!data.access_token || !data.refresh_token) return unavailable();
  return startSession(data as Tokens, request);
}

export async function loginWithCode(request: NextRequest): Promise<NextResponse> {
  const body = await guardedBody(request);
  if (typeof body !== "string") return body;
  const mfaToken = request.cookies.get(MFA_COOKIE)?.value;
  if (!mfaToken) return jsonError(401, "mfa_expired", "Login session expired. Log in again.");
  let code: unknown;
  try {
    code = (JSON.parse(body) as { code?: unknown }).code;
  } catch {
    return jsonError(422, "invalid", "Invalid request.");
  }
  if (typeof code !== "string") return jsonError(422, "invalid", "Invalid request.");
  let upstream: Response;
  try {
    upstream = await callBackend({
      method: "POST",
      path: "auth/2fa/login",
      body: JSON.stringify({ mfa_token: mfaToken, code }),
      incoming: request.headers,
    });
  } catch {
    return unavailable();
  }
  if (!upstream.ok) {
    const expired = upstream.status === 401 && (await upstream.clone().text().catch(() => "")).includes("expired");
    const response = await passThrough(upstream);
    // An expired or used-up mfa token can't be retried: drop it so the page sends the user back.
    if (expired) clearMfaCookie(response.cookies);
    return response;
  }
  return startSession((await upstream.json()) as Tokens, request);
}

export async function register(request: NextRequest): Promise<NextResponse> {
  const body = await guardedBody(request);
  if (typeof body !== "string") return body;
  try {
    return await passThrough(await callBackend({ method: "POST", path: "auth/register", body, incoming: request.headers }));
  } catch {
    return unavailable();
  }
}

/** Public "request access" form: no session needed, CSRF-checked, body passed through. */
export async function accessRequest(request: NextRequest): Promise<NextResponse> {
  const body = await guardedBody(request);
  if (typeof body !== "string") return body;
  try {
    return await passThrough(await callBackend({ method: "POST", path: "access-requests", body, incoming: request.headers }));
  } catch {
    return unavailable();
  }
}

export async function logout(request: NextRequest): Promise<NextResponse> {
  if (!originAllowed(request.method, request.headers.get("origin"))) {
    return jsonError(403, "forbidden_origin", "Cross-site request rejected.");
  }
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value;
  if (refresh) {
    try {
      await callBackend({
        method: "POST",
        path: "auth/logout",
        body: JSON.stringify({ refresh_token: refresh }),
        incoming: request.headers,
      });
    } catch {
      /* clear the cookies anyway */
    }
  }
  const response = new NextResponse(null, { status: 204, headers: { "Cache-Control": "no-store" } });
  clearSessionCookies(response.cookies);
  return response;
}

/**
 * GET /api/auth/refresh?next=/stocks/AAPL : used by proxy.ts when a page is requested after
 * the access cookie expired. Pages never receive the refresh cookie (Path=/api), so they
 * come here, get new cookies and go back. Only ever redirects to a validated relative path.
 */
export async function refreshAndRedirect(request: NextRequest): Promise<NextResponse> {
  const next = safeNext(request.nextUrl.searchParams.get("next"));
  const toLogin = () => {
    const url = new URL("/login", siteOrigin());
    url.searchParams.set("next", next);
    return NextResponse.redirect(url, 303);
  };
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value;
  if (!refresh) {
    const response = toLogin();
    clearSessionCookies(response.cookies);
    return response;
  }
  const result = await refreshSession(refresh, request.headers);
  if (result.kind === "ok") {
    const response = NextResponse.redirect(new URL(next, siteOrigin()), 303);
    setSessionCookies(response.cookies, result.tokens);
    return response;
  }
  const response = toLogin();
  if (result.kind === "invalid") clearSessionCookies(response.cookies);
  return response;
}

export async function setLocale(request: NextRequest): Promise<NextResponse> {
  const body = await guardedBody(request);
  if (typeof body !== "string") return body;
  let locale: unknown;
  try {
    locale = (JSON.parse(body) as { locale?: unknown }).locale;
  } catch {
    locale = null;
  }
  if (typeof locale !== "string" || !LOCALES.has(locale)) return jsonError(422, "invalid", "Unknown language.");
  const response = NextResponse.json({ ok: true });
  setLocaleCookie(response.cookies, locale);
  return response;
}

export function hasSession(request: NextRequest): boolean {
  return Boolean(request.cookies.get(SESSION_COOKIE)?.value);
}

/** /reset-password: token (from the admin's link) + new password. No session, CSRF-checked. */
export async function passwordReset(request: NextRequest): Promise<NextResponse> {
  const body = await guardedBody(request);
  if (typeof body !== "string") return body;
  try {
    return await passThrough(await callBackend({ method: "POST", path: "auth/password-reset", body, incoming: request.headers }));
  } catch {
    return unavailable();
  }
}

/** "Forgot password?": the backend always answers 202 with the same text (no account enumeration). */
export async function forgotPassword(request: NextRequest): Promise<NextResponse> {
  const body = await guardedBody(request);
  if (typeof body !== "string") return body;
  try {
    return await passThrough(await callBackend({ method: "POST", path: "auth/forgot-password", body, incoming: request.headers }));
  } catch {
    return unavailable();
  }
}
