/**
 * The only backend routes the browser may reach through /api/bff/*.
 *
 * Login, refresh, logout and 2FA login are NOT here: they return or take tokens, so they
 * have their own route handlers that keep tokens in httpOnly cookies. /api/v1/internal/*
 * (the Telegram bot's API) can never match.
 */
type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

const SEG = "[A-Za-z0-9][A-Za-z0-9._-]{0,63}"; // ids and symbols (BRK.B, uuids, ints)

const NICK = "[A-Za-z0-9_-]{3,20}"; // community nicknames
const POST = "[0-9]{1,19}";

const RULES: ReadonlyArray<readonly [Method, RegExp]> = (
  [
    ["GET", "users/me"],
    ["PATCH", "users/me"],
    ["POST", "users/me/delete"],
    ["GET", "stocks/search"],
    ["GET", `stocks/${SEG}`],
    ["GET", `stocks/${SEG}/quote`],
    ["GET", `stocks/${SEG}/candles`],
    ["GET", `stocks/${SEG}/news`],
    ["GET", `stocks/${SEG}/earnings`],
    ["GET", "earnings/upcoming"],
    ["GET", "dividends/portfolio"],
    ["GET", "dividends/upcoming"],
    ["GET", `dividends/${SEG}`],
    ["GET", "market/overview"],
    ["GET", "market/heatmap"],
    ["GET", "market/news"],
    ["GET", "watchlists"],
    ["POST", "watchlists"],
    ["GET", `watchlists/${SEG}`],
    ["PATCH", `watchlists/${SEG}`],
    ["DELETE", `watchlists/${SEG}`],
    ["POST", `watchlists/${SEG}/items`],
    ["PUT", `watchlists/${SEG}/items/order`],
    ["DELETE", `watchlists/${SEG}/items/${SEG}`],
    ["GET", "alerts"],
    ["POST", "alerts"],
    ["PATCH", `alerts/${SEG}`],
    ["DELETE", `alerts/${SEG}`],
    ["GET", "notifications"],
    ["POST", `notifications/${SEG}/read`],
    // Paper trading (virtual money only). The backend answers 404 while it is off.
    ["GET", "paper/status"],
    ["GET", "paper/portfolio"],
    ["POST", "paper/portfolio/reset"],
    ["POST", "paper/orders/preview"],
    ["GET", "paper/orders"],
    ["GET", "paper/leaderboard"],
    ["PUT", "paper/leaderboard/profile"],
    ["POST", "paper/orders"],
    ["DELETE", "paper/orders/[0-9]{1,19}"],
    // AI market assistant (explains and analyses; never predicts prices or says buy/sell).
    ["GET", "assistant/status"],
    ["POST", "assistant/chat"],
    // Community: opt-in profiles, stock discussions, follows, reports.
    ["GET", "community/me"],
    ["PUT", "community/me"],
    ["GET", "community/feed"],
    ["GET", `community/users/${NICK}`],
    ["GET", `community/users/${NICK}/posts`],
    ["PUT", `community/users/${NICK}/follow`],
    ["DELETE", `community/users/${NICK}/follow`],
    ["GET", `community/stocks/${SEG}/posts`],
    ["POST", `community/stocks/${SEG}/posts`],
    ["GET", `community/posts/${POST}/comments`],
    ["POST", `community/posts/${POST}/comments`],
    ["DELETE", `community/posts/${POST}`],
    ["POST", `community/posts/${POST}/report`],
    ["POST", "auth/2fa/setup"],
    ["POST", "auth/2fa/verify"],
    ["POST", "auth/2fa/disable"],
    ["POST", "auth/2fa/recovery-codes/regenerate"],
    ["POST", "auth/telegram/link-code"],
    ["DELETE", "auth/telegram"],
    // Superadmin. The backend answers 404 to anyone else, exactly like an unknown path.
    ["GET", "admin/session"],
    ["POST", "admin/session"],
    ["DELETE", "admin/session"],
    ["GET", "admin/status"],
    ["GET", "admin/invites"],
    ["POST", "admin/invites"],
    ["POST", `admin/invites/${SEG}/revoke`],
    ["GET", "admin/requests"],
    ["POST", `admin/requests/${SEG}/approve`],
    ["POST", `admin/requests/${SEG}/reject`],
    ["GET", "admin/users"],
    ["POST", `admin/users/${SEG}/(disable|enable|revoke-sessions)`],
    ["GET", "admin/reports"],
    ["POST", `admin/reports/${POST}/(remove|dismiss)`],
    ["GET", "admin/audit"],
  ] as const
).map(([method, pattern]) => [method, new RegExp(`^${pattern}$`)] as const);

/**
 * Turn the catch-all segments into a backend path ("stocks/AAPL/quote"), or null if the
 * request is not allowed. Segments arrive URL-decoded, so "..", "%2F" tricks and empty
 * parts are rejected before matching.
 */
export function allowedBackendPath(method: string, segments: readonly string[]): string | null {
  if (segments.length === 0 || segments.length > 6) return null;
  for (const segment of segments) {
    if (!/^[A-Za-z0-9._-]+$/.test(segment) || segment === "." || segment === "..") return null;
  }
  if (segments[0] === "internal") return null;
  const path = segments.join("/");
  const upper = method.toUpperCase();
  return RULES.some(([m, re]) => m === upper && re.test(path)) ? path : null;
}
