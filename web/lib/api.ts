/**
 * Browser-side API client. Talks only to our own /api/* routes (same origin, httpOnly
 * cookies); it never sees a token. A "session_expired" answer sends the user to /login.
 */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | null,
    readonly detail: string | null,
  ) {
    super(`HTTP ${status}${code ? ` (${code})` : ""}`);
    this.name = "ApiError";
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  query?: Query;
}

function queryString(query: Query | undefined): string {
  if (!query) return "";
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== "") params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `?${text}` : "";
}

async function toError(response: Response): Promise<ApiError> {
  let code: string | null = null;
  let detail: string | null = null;
  try {
    const body = (await response.json()) as { code?: unknown; detail?: unknown };
    code = typeof body.code === "string" ? body.code : null;
    detail = typeof body.detail === "string" ? body.detail : null;
  } catch {
    /* not JSON */
  }
  return new ApiError(response.status, code, detail);
}

export function loginUrl(): string {
  const next = `${window.location.pathname}${window.location.search}`;
  return `/login?next=${encodeURIComponent(next)}`;
}

/** Low-level call to one of our route handlers, e.g. request("/api/auth/login", ...). */
export async function request<T>(url: string, { method = "GET", body, query }: RequestOptions = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${url}${queryString(query)}`, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? { Accept: "application/json" } : { Accept: "application/json", "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "network", null);
  }
  if (!response.ok) {
    const error = await toError(response);
    if (error.code === "session_expired" && typeof window !== "undefined") window.location.assign(loginUrl());
    throw error;
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/** A backend call through the BFF: api("stocks/AAPL/quote"). */
export function api<T>(path: string, options?: RequestOptions): Promise<T> {
  const clean = path.replace(/^\/+/, "");
  return request<T>(`/api/bff/${clean}`, options);
}

export function seg(value: string): string {
  return encodeURIComponent(value);
}
