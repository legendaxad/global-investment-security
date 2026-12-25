/**
 * The superadmin pages' data: types of /api/v1/admin/* responses and the pure helpers the
 * views use (unit tested in tests/unit/admin.test.ts).
 */
export type Level = "ok" | "warn" | "error" | "unknown";

export interface AdminSession {
  two_factor_enabled: boolean;
  password_set: boolean;
  unlocked: boolean;
  expires_at: string | null;
  locked_seconds: number;
  session_minutes: number;
  /** "open": the Invites tab is hidden (invites still work). */
  registration_mode?: "open" | "invite" | "closed";
}

export type InviteStatus = "unused" | "used" | "expired" | "revoked";

export interface Invite {
  id: string;
  prefix: string | null;
  note: string | null;
  status: InviteStatus;
  created_at: string;
  expires_at: string | null;
  used_at: string | null;
  used_by_email: string | null;
  revoked_at: string | null;
}

export interface CreatedInvite extends Invite {
  code: string;
  link: string;
}

export interface AccessRequest {
  id: string;
  name: string;
  email: string;
  reason: string;
  telegram_username: string | null;
  language: string;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  decided_at: string | null;
  decision_note: string | null;
  has_account: boolean;
  invite: Invite | null;
}

export interface AdminUser {
  id: string;
  email: string;
  display_name: string;
  created_at: string;
  last_login_at: string | null;
  is_2fa_enabled: boolean;
  telegram_linked: boolean;
  role: "user" | "superadmin";
  is_active: boolean;
}

export interface AdminUsersPage {
  items: AdminUser[];
  total: number;
  page: number;
  limit: number;
}

/** A community post with open reports. */
export interface ReportedPost {
  id: number;
  parent_id: number | null;
  symbol: string;
  body: string;
  created_at: string;
  nickname: string | null;
  author_email: string;
  reports: number;
  reasons: Record<string, number>;
}

export interface AuditItem {
  id: number;
  event: string;
  created_at: string;
  email: string | null;
  ip: string | null;
  details: Record<string, unknown> | null;
}

export interface AuditPage {
  items: AuditItem[];
  next_cursor: number | null;
}

export interface ServiceStatus {
  name: string;
  level: Level;
  last_seen: string | null;
  age_seconds: number | null;
  interval_seconds: number;
  detail: string | null;
}

export interface ProviderStatus {
  name: string;
  configured: boolean;
  calls_last_minute: number;
  limit_per_minute: number;
  rate_limited_last_hour: number;
  last_error: { at: string; error: string; kind: string } | null;
  level: Level;
}

export interface StatusSnapshot {
  generated_at: string;
  level: Level;
  services: ServiceStatus[];
  database: {
    level: Level;
    size_bytes: number | null;
    connections: number | null;
    max_connections: number | null;
    alembic_revision: string | null;
    rows: Record<string, number>;
  };
  redis: {
    level: Level;
    used_bytes: number | null;
    max_bytes: number | null;
    percent: number | null;
    keys: number | null;
    evicted_keys: number | null;
    oom_errors: number | null;
  };
  providers: { level: Level; items: ProviderStatus[]; quote_cache_hits_last_hour: number };
  alerts: {
    level: Level;
    active: number;
    notifications_24h: Record<"queued" | "sent" | "failed" | "expired", number>;
    last_check: { at: string; summary: string } | null;
  };
  security: {
    level: Level;
    failed_logins_24h: number;
    failed_admin_attempts_24h: number;
    rate_limited_ips: number;
    recent_events: AuditItem[];
  };
  host: {
    level: Level;
    mem_total: number | null;
    mem_available: number | null;
    swap_total: number | null;
    swap_free: number | null;
    uptime_seconds: number | null;
    disk_free: number | null;
    disk_total: number | null;
  };
  app: {
    level: Level;
    version: string;
    environment: string;
    registration_mode: string;
    certificate: { expires_at: string | null; days_left: number | null; level: Level } | null;
    backup: { finished_at: string | null; age_hours: number | null; level: Level; file: string | null; size_bytes: number | null } | null;
  };
}

export const AUDIT_EVENTS = [
  "register", "login_success", "login_failed", "login_rate_limited", "logout", "refresh", "refresh_reuse_detected",
  "password_changed", "2fa_setup_started", "2fa_enabled", "2fa_disabled", "2fa_failed", "recovery_code_used",
  "telegram_linked", "telegram_unlinked", "account_deleted", "access_requested",
  "admin_role_changed", "admin_password_set", "admin_login_success", "admin_login_failed", "admin_locked",
  "admin_logout", "admin_bot_unlock", "admin_bot_unlock_failed", "admin_bot_lock", "admin_access_denied",
  "admin_invite_created", "admin_invite_revoked", "admin_user_disabled", "admin_user_enabled",
  "admin_sessions_revoked", "admin_request_approved", "admin_request_rejected",
] as const;

/** The sections of the status page, in display order. */
export const SECTIONS = ["services", "app", "host", "database", "redis", "providers", "alerts", "security"] as const;
export type Section = (typeof SECTIONS)[number];

export function sectionLevel(snapshot: StatusSnapshot, section: Section): Level {
  if (section === "services") return worst(snapshot.services.map((s) => s.level));
  return snapshot[section].level;
}

const ORDER: Level[] = ["error", "warn", "unknown", "ok"];

export function worst(levels: Level[]): Level {
  for (const level of ORDER) if (levels.includes(level)) return level;
  return "ok";
}

/** Tailwind classes for a level (green / amber / red / grey), light and dark. */
export function levelClasses(level: Level): { dot: string; border: string; text: string } {
  switch (level) {
    case "ok":
      return { dot: "bg-emerald-500", border: "border-l-emerald-500", text: "text-emerald-700 dark:text-emerald-300" };
    case "warn":
      return { dot: "bg-amber-500", border: "border-l-amber-500", text: "text-amber-700 dark:text-amber-300" };
    case "error":
      return { dot: "bg-red-600", border: "border-l-red-600", text: "text-red-700 dark:text-red-300" };
    default:
      return { dot: "bg-slate-400", border: "border-l-slate-400", text: "text-slate-600 dark:text-slate-400" };
  }
}

/** 1536 -> "1.5 KB"; null -> "—". Binary units, as /proc/meminfo and Redis report them. */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (Math.abs(value) >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${unit === 0 ? value : value.toFixed(value >= 100 ? 0 : 1)} ${units[unit]}`;
}

/** 95 -> "1m 35s", 7200 -> "2h 0m", 200000 -> "2d 7h". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || seconds < 0) return "—";
  const s = Math.floor(seconds);
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`;
  return `${Math.floor(s / 86400)}d ${Math.floor((s % 86400) / 3600)}h`;
}

export function percentOf(part: number | null | undefined, whole: number | null | undefined): number | null {
  if (part === null || part === undefined || !whole) return null;
  return Math.round((100 * part) / whole);
}

export function inviteChipClasses(status: InviteStatus): string {
  return {
    unused: "bg-emerald-50 text-emerald-800 ring-emerald-600/20 dark:bg-emerald-950 dark:text-emerald-200",
    used: "bg-sky-50 text-sky-800 ring-sky-600/20 dark:bg-sky-950 dark:text-sky-200",
    expired: "bg-slate-100 text-slate-700 ring-slate-500/20 dark:bg-slate-800 dark:text-slate-300",
    revoked: "bg-red-50 text-red-800 ring-red-600/20 dark:bg-red-950 dark:text-red-200",
  }[status];
}

export interface AuditFilters {
  event: string;
  email: string;
  since: string; // yyyy-mm-dd from <input type="date">, or ""
  until: string;
}

/** Query parameters for GET admin/audit. Dates are whole days in the browser's time zone. */
export function auditQuery(filters: AuditFilters, cursor: number | null, limit = 50): Record<string, string | number> {
  const query: Record<string, string | number> = { limit };
  if (filters.event) query.event = filters.event;
  if (filters.email.trim()) query.email = filters.email.trim().toLowerCase();
  if (filters.since) query.since = new Date(`${filters.since}T00:00:00`).toISOString();
  if (filters.until) {
    const end = new Date(`${filters.until}T00:00:00`);
    end.setDate(end.getDate() + 1); // "until" includes that whole day
    query.until = end.toISOString();
  }
  if (cursor !== null) query.cursor = cursor;
  return query;
}

/** Where to go after unlocking: only somewhere under /admin. */
export function safeAdminNext(next: string | null | undefined): string {
  if (!next || !/^\/admin(\/[a-z-]*)?$/.test(next)) return "/admin";
  return next;
}

/**
 * Summary lines for a status card, as [label, value] pairs. A label is a translation key under
 * admin.line_*, or "@name" for a name shown as it is (a service, provider or table).
 */
export function cardLines(snapshot: StatusSnapshot, section: Section): Array<[string, string]> {
  switch (section) {
    case "services":
      return snapshot.services.map((s) => [`@${s.name}`, s.age_seconds === null ? "—" : formatDuration(s.age_seconds)]);
    case "app": {
      const { app } = snapshot;
      return [
        ["version", app.version],
        ["environment", app.environment],
        ["registration", app.registration_mode],
        ["certificate", app.certificate?.days_left !== null && app.certificate?.days_left !== undefined ? `${app.certificate.days_left}d` : "—"],
        ["backup", app.backup?.age_hours !== null && app.backup?.age_hours !== undefined ? `${app.backup.age_hours}h` : "—"],
      ];
    }
    case "host": {
      const { host } = snapshot;
      const swapUsed = host.swap_total !== null && host.swap_free !== null ? host.swap_total - host.swap_free : null;
      return [
        ["memoryAvailable", `${formatBytes(host.mem_available)} / ${formatBytes(host.mem_total)}`],
        ["swapUsed", `${formatBytes(swapUsed)} / ${formatBytes(host.swap_total)}`],
        ["diskFree", `${formatBytes(host.disk_free)} / ${formatBytes(host.disk_total)}`],
        ["uptime", formatDuration(host.uptime_seconds)],
      ];
    }
    case "database": {
      const { database } = snapshot;
      return [
        ["size", formatBytes(database.size_bytes)],
        ["connections", database.connections === null ? "—" : `${database.connections} / ${database.max_connections ?? "—"}`],
        ...Object.entries(database.rows).map(([table, n]): [string, string] => [`@${table}`, String(n)]),
        ["revision", database.alembic_revision ?? "—"],
      ];
    }
    case "redis": {
      const { redis } = snapshot;
      return [
        ["memory", `${formatBytes(redis.used_bytes)} / ${formatBytes(redis.max_bytes)}${redis.percent === null ? "" : ` (${redis.percent}%)`}`],
        ["keys", redis.keys === null ? "—" : String(redis.keys)],
        ["evictions", redis.evicted_keys === null ? "—" : String(redis.evicted_keys)],
        ["oomErrors", redis.oom_errors === null ? "—" : String(redis.oom_errors)],
      ];
    }
    case "providers":
      return [
        ...snapshot.providers.items.map((p): [string, string] => [
          `@${p.name}`,
          p.configured ? `${p.calls_last_minute}/${p.limit_per_minute} · ${p.rate_limited_last_hour}×429` : "—",
        ]),
        ["cacheHits", String(snapshot.providers.quote_cache_hits_last_hour)],
      ];
    case "alerts": {
      const n = snapshot.alerts.notifications_24h;
      return [
        ["activeAlerts", String(snapshot.alerts.active)],
        ["notifications24h", `${n.queued} / ${n.sent} / ${n.failed} / ${n.expired}`],
      ];
    }
    case "security":
      return [
        ["failedLogins", String(snapshot.security.failed_logins_24h)],
        ["failedAdmin", String(snapshot.security.failed_admin_attempts_24h)],
        ["rateLimitedIps", String(snapshot.security.rate_limited_ips)],
      ];
  }
}
