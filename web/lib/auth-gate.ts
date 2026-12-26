/**
 * Which pages need a session, and where to send a visitor who has none.
 * Pure function so it is unit tested without a server.
 */
import { safeNext } from "./safe-next";

export const PROTECTED_PREFIXES = ["/dashboard", "/search", "/compare", "/stocks", "/watchlists", "/alerts", "/notifications", "/settings", "/paper", "/dividends", "/assistant", "/community", "/u"];
const AUTH_PAGES = ["/login", "/register"];

export function isProtected(pathname: string): boolean {
  return PROTECTED_PREFIXES.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

export interface GateInput {
  pathname: string;
  search: string;
  hasAccess: boolean; // gis_at cookie present
  hasSession: boolean; // gis_sess marker present (a refresh cookie exists on /api)
}

/** null = let the request through; otherwise the relative URL to redirect to. */
export function gate({ pathname, search, hasAccess, hasSession }: GateInput): string | null {
  // /admin: a session whose access cookie expired is refreshed first, as for any app page.
  // Without any session there is no redirect: proxy.ts answers 404 (the page isn't revealed).
  if ((pathname === "/admin" || pathname.startsWith("/admin/")) && !hasAccess && hasSession) {
    return `/api/auth/refresh?next=${encodeURIComponent(safeNext(`${pathname}${search}`))}`;
  }
  if (isProtected(pathname)) {
    if (hasAccess) return null;
    const next = encodeURIComponent(safeNext(`${pathname}${search}`));
    return hasSession ? `/api/auth/refresh?next=${next}` : `/login?next=${next}`;
  }
  if ((hasAccess || hasSession) && AUTH_PAGES.includes(pathname)) return "/dashboard";
  return null;
}
