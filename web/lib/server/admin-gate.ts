/**
 * Is the caller THE superadmin? Asked of the backend (GET /api/v1/admin/session answers 200 for
 * the superadmin and a plain 404 for everyone else). Used by proxy.ts and the /admin layout, so
 * /admin and /admin/* are a normal "page not found" for anyone else: no redirect, no hint.
 */
import { callBackend } from "./backend";

export function isAdminPath(pathname: string): boolean {
  return pathname === "/admin" || pathname.startsWith("/admin/");
}

export async function isSuperadmin(accessToken: string | undefined, incoming?: Headers): Promise<boolean> {
  if (!accessToken) return false;
  try {
    const response = await callBackend({ method: "GET", path: "admin/session", accessToken, incoming });
    // 429 too: the backend rate-limits only after it has accepted the superadmin (everyone
    // else gets 404 first), so a busy superadmin sees "too many requests", not a fake 404.
    return response.status === 200 || response.status === 429;
  } catch {
    return false; // backend down: show nothing rather than something
  }
}
