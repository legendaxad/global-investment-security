/** Server-side calls to the FastAPI backend (BACKEND_URL is never exposed to the browser). */
import { backendUrl, trustProxyHeaders } from "./config";

export const API_PREFIX = "/api/v1";
const TIMEOUT_MS = 20_000;
// The AI assistant may look up data several times before it answers (backend deadline: 100 s).
// Nginx allows 120 s for this one path (nginx/templates/default.conf.template).
const SLOW_PATHS: Readonly<Record<string, number>> = { "assistant/chat": 110_000 };

export function timeoutFor(path: string): number {
  return SLOW_PATHS[path] ?? TIMEOUT_MS;
}

export interface BackendCall {
  method: string;
  path: string; // relative to /api/v1, e.g. "stocks/AAPL" or "auth/login"
  search?: string; // "?q=apple" or ""
  body?: string;
  accessToken?: string;
  incoming?: Headers; // the browser's request headers (user agent, forwarded ip)
}

/**
 * The client's IP for the backend's login rate limits and audit log.
 *
 * Production chain: client -> Nginx -> this BFF -> backend. Nginx sets X-Real-IP to the TCP
 * peer address (and replaces X-Forwarded-For). With TRUST_PROXY_HEADERS=true we read ONLY
 * X-Real-IP; a client-supplied X-Forwarded-For is never used or forwarded.
 *
 * Without a trusted proxy we forward nothing: Next.js route handlers can't see the socket
 * address, and the only socket-derived value (x-forwarded-for, filled by Next only when the
 * client didn't send one) is client-controlled. The backend then sees our container as the
 * peer, which is safe (just coarse) and only happens in local development.
 */
export function clientIp(incoming: Headers | undefined): string | null {
  if (!trustProxyHeaders()) return null;
  return parseIp(incoming?.get("x-real-ip") ?? null);
}

const IPV4 = /^(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(\.(25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}$/;

/** A syntactically valid IPv4 or IPv6 address, or null. */
export function parseIp(raw: string | null): string | null {
  const value = raw?.trim() ?? "";
  if (!value || value.length > 45) return null;
  if (IPV4.test(value)) return value;
  if (value.includes(":") && /^[0-9a-fA-F:.]+$/.test(value)) {
    try {
      return new URL(`http://[${value}]/`).hostname.slice(1, -1); // normalizes, throws if invalid
    } catch {
      return null;
    }
  }
  return null;
}

export function forwardHeaders(incoming: Headers | undefined): Record<string, string> {
  const headers: Record<string, string> = {};
  const ua = incoming?.get("user-agent");
  if (ua) headers["User-Agent"] = ua.slice(0, 512);
  const ip = clientIp(incoming);
  if (ip) headers["X-Forwarded-For"] = ip; // exactly one entry, written by us
  return headers;
}

export async function callBackend(call: BackendCall): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json", ...forwardHeaders(call.incoming) };
  if (call.body !== undefined) headers["Content-Type"] = "application/json";
  if (call.accessToken) headers.Authorization = `Bearer ${call.accessToken}`;
  return fetch(`${backendUrl()}${API_PREFIX}/${call.path}${call.search ?? ""}`, {
    method: call.method,
    headers,
    body: call.body,
    redirect: "manual",
    cache: "no-store",
    signal: AbortSignal.timeout(timeoutFor(call.path)),
  });
}
