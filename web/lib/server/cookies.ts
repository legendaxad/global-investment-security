/**
 * Auth cookies. All httpOnly: JavaScript in the browser can never read a token.
 *
 *  gis_at   access token   Path=/      max-age = access token lifetime
 *  gis_rt   refresh token  Path=/api   only route handlers receive it, never pages or assets
 *  gis_sess "1"            Path=/      tells proxy.ts a refresh token exists (holds no secret)
 *  gis_mfa  mfa_token      Path=/api/auth/2fa  5 minutes, between password and code
 */
import { isSecure, refreshMaxAgeSeconds } from "./config";

export const ACCESS_COOKIE = "gis_at";
export const REFRESH_COOKIE = "gis_rt";
export const SESSION_COOKIE = "gis_sess";
export const MFA_COOKIE = "gis_mfa";
export const LOCALE_COOKIE = "NEXT_LOCALE";

export const REFRESH_PATH = "/api";
export const MFA_PATH = "/api/auth/2fa";
export const MFA_MAX_AGE = 300;

export interface CookieSpec {
  name: string;
  value: string;
  httpOnly: boolean;
  secure: boolean;
  sameSite: "lax";
  path: string;
  maxAge: number;
}

/** Anything with Next's ResponseCookies `set` (NextResponse.cookies). */
export interface CookieSink {
  set(spec: CookieSpec): unknown;
}

export interface Tokens {
  access_token: string;
  refresh_token: string;
  expires_in: number;
}

function spec(name: string, value: string, path: string, maxAge: number): CookieSpec {
  return { name, value, httpOnly: true, secure: isSecure(), sameSite: "lax", path, maxAge };
}

export function setSessionCookies(sink: CookieSink, tokens: Tokens): void {
  const refreshAge = refreshMaxAgeSeconds();
  sink.set(spec(ACCESS_COOKIE, tokens.access_token, "/", Math.max(1, tokens.expires_in)));
  sink.set(spec(REFRESH_COOKIE, tokens.refresh_token, REFRESH_PATH, refreshAge));
  sink.set(spec(SESSION_COOKIE, "1", "/", refreshAge));
}

export function clearSessionCookies(sink: CookieSink): void {
  sink.set(spec(ACCESS_COOKIE, "", "/", 0));
  sink.set(spec(REFRESH_COOKIE, "", REFRESH_PATH, 0));
  sink.set(spec(SESSION_COOKIE, "", "/", 0));
  sink.set(spec(MFA_COOKIE, "", MFA_PATH, 0));
}

export function setMfaCookie(sink: CookieSink, mfaToken: string, expiresIn: number): void {
  sink.set(spec(MFA_COOKIE, mfaToken, MFA_PATH, Math.min(MFA_MAX_AGE, Math.max(1, expiresIn))));
}

export function clearMfaCookie(sink: CookieSink): void {
  sink.set(spec(MFA_COOKIE, "", MFA_PATH, 0));
}

/** The language cookie is not a secret; it is httpOnly anyway because only the server reads it. */
export function setLocaleCookie(sink: CookieSink, locale: string): void {
  sink.set({ ...spec(LOCALE_COOKIE, locale, "/", 365 * 86_400) });
}
