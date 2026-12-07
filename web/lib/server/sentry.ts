/**
 * Minimal, dependency-free Sentry reporting for server errors (only when SENTRY_DSN is set).
 *
 * We send the error type, message and stack, the route path (no query string), and the
 * method. Never headers, cookies, bodies or query strings, so tokens can't leak. Messages
 * are scrubbed of anything that looks like a bearer token or JWT.
 */

interface Dsn {
  key: string;
  url: string;
}

export function parseDsn(raw: string | undefined): Dsn | null {
  if (!raw) return null;
  try {
    const u = new URL(raw);
    const project = u.pathname.replace(/^\/+/, "");
    if (!u.username || !/^\d+$/.test(project) || !["https:", "http:"].includes(u.protocol)) return null;
    return { key: u.username, url: `${u.protocol}//${u.host}/api/${project}/envelope/` };
  } catch {
    return null;
  }
}

const SECRETISH = /(bearer\s+)[\w.~+/=-]+|eyJ[\w-]+\.[\w-]+\.[\w-]+|((?:token|password|secret|code|cookie)=)[^&\s]+/gi;

export function scrubText(text: string): string {
  return text.replace(SECRETISH, (_m, bearer: string | undefined, kv: string | undefined) => `${bearer ?? kv ?? ""}[Filtered]`);
}

export function buildEvent(error: unknown, request: { path: string; method: string }) {
  const err = error instanceof Error ? error : new Error(String(error));
  return {
    event_id: crypto.randomUUID().replaceAll("-", ""),
    timestamp: Date.now() / 1000,
    platform: "javascript",
    level: "error",
    server_name: "web",
    environment: process.env["SENTRY_ENVIRONMENT"] ?? "production",
    exception: { values: [{ type: err.name, value: scrubText(err.message) }] },
    extra: { stack: scrubText(err.stack ?? "").slice(0, 8000) },
    request: { url: request.path.split("?")[0], method: request.method },
  };
}

export async function reportError(error: unknown, request: { path: string; method: string }): Promise<void> {
  const dsn = parseDsn(process.env["SENTRY_DSN"]);
  if (!dsn) return;
  const event = buildEvent(error, request);
  const body = `${JSON.stringify({ event_id: event.event_id, sent_at: new Date().toISOString() })}\n${JSON.stringify({ type: "event" })}\n${JSON.stringify(event)}\n`;
  try {
    await fetch(dsn.url, {
      method: "POST",
      headers: { "Content-Type": "application/x-sentry-envelope", "X-Sentry-Auth": `Sentry sentry_version=7, sentry_key=${dsn.key}, sentry_client=gis-web/1.0` },
      body,
      signal: AbortSignal.timeout(3000),
    });
  } catch {
    // Reporting must never break the request.
  }
}
