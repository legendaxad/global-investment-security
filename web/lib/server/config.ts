/**
 * Server-only settings, read at runtime (never inlined into the client bundle).
 * Bracket access keeps Next.js from replacing NEXT_PUBLIC_* at build time.
 */
function env(name: string): string | undefined {
  const value = process.env[name];
  return value === undefined || value === "" ? undefined : value;
}

export function backendUrl(): string {
  return (env("BACKEND_URL") ?? "http://localhost:8000").replace(/\/+$/, "");
}

/** The site's own origin, e.g. "http://localhost:3000" (used for the CSRF Origin check). */
export function siteOrigin(): string {
  const raw = env("NEXT_PUBLIC_SITE_URL") ?? "http://localhost:3000";
  return new URL(raw).origin;
}

/** True in production (HTTPS): Secure cookies, HSTS, upgrade-insecure-requests. */
export function isSecure(): boolean {
  return env("COOKIE_SECURE") === "true";
}

/** Forward the client's IP to the backend only when a trusted proxy (Nginx) sets it. */
export function trustProxyHeaders(): boolean {
  return env("TRUST_PROXY_HEADERS") === "true";
}

/** Refresh-token lifetime (backend REFRESH_TOKEN_DAYS, default 30 days). */
export function refreshMaxAgeSeconds(): number {
  const days = Number(env("REFRESH_TOKEN_DAYS") ?? "30");
  return Math.max(1, Number.isFinite(days) ? days : 30) * 86_400;
}

/** Cloudflare Turnstile site key (public, shown in the page). Empty = no CAPTCHA widget. */
export function turnstileSiteKey(): string | null {
  const key = env("TURNSTILE_SITE_KEY");
  return key && /^[0-9A-Za-z_-]{10,100}$/.test(key) ? key : null;
}
