import { NextRequest } from "next/server";
import { vi } from "vitest";

export const SITE = "http://site.test";
export const BACKEND = "http://backend.test";

export function setEnv(extra: Record<string, string> = {}) {
  process.env.BACKEND_URL = BACKEND;
  process.env.NEXT_PUBLIC_SITE_URL = SITE;
  process.env.COOKIE_SECURE = "false";
  delete process.env.TRUST_PROXY_HEADERS;
  Object.assign(process.env, extra);
}

export function req(
  path: string,
  { method = "GET", cookies = {}, origin, body, headers = {} }: {
    method?: string;
    cookies?: Record<string, string>;
    origin?: string | null;
    body?: unknown;
    headers?: Record<string, string>;
  } = {},
): NextRequest {
  const h = new Headers(headers);
  const cookie = Object.entries(cookies).map(([k, v]) => `${k}=${v}`).join("; ");
  if (cookie) h.set("cookie", cookie);
  if (origin !== null) h.set("origin", origin ?? SITE);
  if (body !== undefined) h.set("content-type", "application/json");
  return new NextRequest(`${SITE}${path}`, { method, headers: h, body: body === undefined ? undefined : JSON.stringify(body) });
}

export function json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(status === 204 ? null : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

export type Call = { url: string; method: string; headers: Headers; body: string | null };

/** Replace global fetch with a router; returns the recorded calls. */
export function mockBackend(handler: (call: Call) => Response | Promise<Response>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const call: Call = {
        url: String(url),
        method: init.method ?? "GET",
        headers: new Headers(init.headers),
        body: (init.body as string | undefined) ?? null,
      };
      calls.push(call);
      return handler(call);
    }),
  );
  return calls;
}

export const TOKENS = { access_token: "new-access", refresh_token: "new-refresh", token_type: "bearer", expires_in: 900 };
