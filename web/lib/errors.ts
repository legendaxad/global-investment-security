/**
 * Map a failed request to a translation key under "errors.*". Users never see raw backend
 * text: known codes and known messages get their own text, the rest a generic one.
 */
import { ApiError } from "./api";

export const ERROR_CODES = [
  "symbol_not_found",
  "already_in_watchlist",
  "watchlist_full",
  "not_in_watchlist",
  "alert_limit",
  "alert_not_found",
  "invalid_threshold",
  "not_linked",
  "already_linked",
  "rate_limited",
  "invalid_code",
  "invite_invalid",
  "nickname_taken",
  "nickname_invalid",
  "registration_closed",
  "session_expired",
  "mfa_expired",
  "forbidden_origin",
  "unavailable",
  "network",
  "admin_invalid",
  "admin_locked",
  "admin_password_not_set",
  "invite_not_unused",
  "request_decided",
  "cannot_disable_self",
  "captcha_failed",
  "captcha_unavailable",
  "signups_paused",
  "reset_invalid",
  "password_is_email",
  "paper_disabled",
  "paper_us_only",
  "paper_no_quote",
  "paper_bad_qty",
  "paper_conflict",
  "paper_daily_limit",
  "paper_pending_limit",
  "paper_position_limit",
  "paper_insufficient_cash",
  "paper_insufficient_shares",
  "paper_order_not_found",
  "paper_order_not_pending",
  "paper_reset_limit",
  "assistant_disabled",
  "assistant_rate_limited",
  "assistant_daily_limit",
  "assistant_busy",
  "assistant_unavailable",
  "assistant_timeout",
  "community_profile_required",
  "profile_not_found",
  "post_not_found",
  "post_rate_limited",
  "cannot_follow_self",
  "follow_limit",
  "cannot_report_self",
] as const;

// Codes that aren't valid message keys as they are.
const CODE_KEYS: Record<string, string> = { "2fa_required": "twofa_required" };

// Backend errors that have no `code` yet: matched on their (stable, English) detail text.
const DETAILS: ReadonlyArray<readonly [RegExp, string]> = [
  [/^Invalid email or password/, "invalid_credentials"],
  [/^Too many failed login attempts/, "too_many_attempts"],
  [/^This email cannot be used/, "email_taken"],
  [/^Invalid code/, "invalid_code"],
  [/^Invalid password/, "invalid_password"],
  [/^Login session expired/, "mfa_expired"],
  [/already enabled/, "twofa_already_enabled"],
  [/^Start two-factor setup first/, "twofa_setup_first"],
  [/is not enabled/, "twofa_not_enabled"],
  [/^You can have at most \d+ watchlists/, "watchlist_limit"],
  [/^Two-factor authentication is not configured/, "unavailable"],
];

export function errorKey(error: unknown): string {
  if (!(error instanceof ApiError)) return "errors.generic";
  if (error.code && CODE_KEYS[error.code]) return `errors.${CODE_KEYS[error.code]}`;
  if (error.code && (ERROR_CODES as readonly string[]).includes(error.code)) return `errors.${error.code}`;
  if (error.detail) {
    for (const [pattern, key] of DETAILS) if (pattern.test(error.detail)) return `errors.${key}`;
  }
  if (error.status === 0) return "errors.network";
  if (error.status === 429) return "errors.rate_limited";
  if (error.status === 404) return "errors.not_found";
  if (error.status === 409) return "errors.conflict";
  if (error.status === 422 || error.status === 400) return "errors.invalid";
  if (error.status >= 500) return "errors.unavailable";
  return "errors.generic";
}
