/**
 * Refresh-token rotation with a per-session, in-process lock.
 *
 * The backend rotates refresh tokens and treats a second use of an old one as theft
 * (it revokes every session). When several requests hit an expired access token at once,
 * they all carry the same refresh token: only the first may call /auth/refresh, the others
 * wait for and reuse its result. Results are remembered briefly, because requests the
 * browser sent before it received the new cookies still carry the old token.
 */
import { createHash } from "node:crypto";

import { callBackend } from "./backend";
import type { Tokens } from "./cookies";

export type RefreshResult =
  | { kind: "ok"; tokens: Tokens }
  | { kind: "invalid" } // the refresh token was rejected: log the user out
  | { kind: "unavailable" }; // backend down: keep the cookies, try later

const RECENT_MS = 60_000;
const inFlight = new Map<string, Promise<RefreshResult>>();
const recent = new Map<string, { at: number; result: RefreshResult }>();

function key(refreshToken: string): string {
  // Never keep raw tokens as map keys.
  return createHash("sha256").update(refreshToken).digest("hex");
}

async function doRefresh(refreshToken: string, incoming?: Headers): Promise<RefreshResult> {
  try {
    const response = await callBackend({
      method: "POST",
      path: "auth/refresh",
      body: JSON.stringify({ refresh_token: refreshToken }),
      incoming,
    });
    if (response.ok) {
      const tokens = (await response.json()) as Tokens;
      if (tokens.access_token && tokens.refresh_token) return { kind: "ok", tokens };
      return { kind: "unavailable" };
    }
    if (response.status === 401 || response.status === 400 || response.status === 422) return { kind: "invalid" };
    return { kind: "unavailable" };
  } catch {
    return { kind: "unavailable" };
  }
}

export function refreshSession(refreshToken: string, incoming?: Headers): Promise<RefreshResult> {
  const k = key(refreshToken);
  const now = Date.now();
  for (const [stale, entry] of recent) if (now - entry.at > RECENT_MS) recent.delete(stale);

  const done = recent.get(k);
  if (done) return Promise.resolve(done.result);
  const running = inFlight.get(k);
  if (running) return running;

  const promise = doRefresh(refreshToken, incoming).then((result) => {
    if (result.kind !== "unavailable") recent.set(k, { at: Date.now(), result });
    inFlight.delete(k);
    return result;
  });
  inFlight.set(k, promise);
  return promise;
}

/** For tests. */
export function resetRefreshState(): void {
  inFlight.clear();
  recent.clear();
}
