/** Server-side calls to the FastAPI backend (BACKEND_URL is never exposed to the browser). */
import { backendUrl, trustProxyHeaders } from "./config";

export const API_PREFIX = "/api/v1";
const TIMEOUT_MS = 20_000;

export interface BackendCall {
  method: string;
  path: string; // relative to /api/v1, e.g. "stocks/AAPL" or "auth/login"
  search?: string; // "?q=apple" or ""
  body?: string;
  accessToken?: string;
  incoming?: Headers; // the browser's request headers (user agent, forwarded ip)
}

export function forwardHeaders(incoming: Headers | undefined): Record<string, string> {
  const headers: Record<string, string> = {};
  const ua = incoming?.get("user-agent");
  if (ua) headers["User-Agent"] = ua.slice(0, 512);
  if (trustProxyHeaders()) {
    // Nginx (production) overwrites X-Forwarded-For with the client address; we pass on
    // only the first entry. Without a trusted proxy it is client-controlled, so ignored.
    const ip = incoming?.get("x-forwarded-for")?.split(",")[0]?.trim();
    if (ip && /^[0-9a-fA-F:.]{2,45}$/.test(ip)) headers["X-Forwarded-For"] = ip;
  }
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
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
}
