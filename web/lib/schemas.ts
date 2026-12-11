/**
 * Form validation. Limits mirror the backend; messages are i18n keys under "validation.*".
 * The backend validates again: these only give quick, translated feedback.
 */
import { z } from "zod";

import { LOCALES } from "./locales";
import { ALERT_CONDITIONS } from "./types";

// Our CSP forbids eval: tell zod not to probe for `new Function` (it would log a violation).
z.config({ jitless: true });

const email = z.string().trim().min(1, "validation.required").max(254, "validation.tooLong").pipe(z.email("validation.email"));
const displayName = z.string().trim().min(1, "validation.required").max(60, "validation.tooLong");

export const registerSchema = z
  .object({
    email,
    display_name: displayName,
    password: z.string().min(10, "validation.passwordMin").max(128, "validation.tooLong"),
    confirm: z.string(),
    // Only used (and then required) when sign-up is by invitation: see inviteRegisterSchema.
    invite_code: z.string().trim().max(40, "validation.tooLong").optional(),
  })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "validation.passwordsDiffer" })
  .refine((v) => v.password.trim().toLowerCase() !== v.email.toLowerCase(), {
    path: ["password"],
    message: "validation.passwordIsEmail",
  });

/** Sign-up while REGISTRATION_MODE=invite: the invite code is required too. */
export const inviteRegisterSchema = registerSchema.refine((v) => (v.invite_code ?? "").length > 0, {
  path: ["invite_code"],
  message: "validation.required",
});

/** /reset-password: the token comes from the link (#token=...), only the password is typed. */
export const passwordResetSchema = z
  .object({
    password: z.string().min(10, "validation.passwordMin").max(128, "validation.tooLong"),
    confirm: z.string(),
  })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "validation.passwordsDiffer" });

/** The token part of a reset link's fragment, or null when it doesn't look like one. */
export function resetTokenFromHash(hash: string): string | null {
  const token = new URLSearchParams(hash.replace(/^#/, "")).get("token");
  return token && /^[A-Za-z0-9_-]{20,100}$/.test(token) ? token : null;
}

/** /forgot-password: only the email; the answer is the same whether or not it has an account. */
export const forgotPasswordSchema = z.object({ email });

export const loginSchema = z.object({
  email,
  password: z.string().min(1, "validation.required").max(128, "validation.tooLong"),
});

const TOTP = /^\d{6}$/;
const RECOVERY = /^[A-Za-z0-9]{4}-?[A-Za-z0-9]{4}$/;

/** Login second step: a 6-digit code or an XXXX-XXXX recovery code. */
export const loginCodeSchema = z.object({
  code: z
    .string()
    .transform((v) => v.replace(/\s+/g, ""))
    .refine((v) => TOTP.test(v) || RECOVERY.test(v), "validation.code"),
});

export const totpSchema = z.object({
  code: z
    .string()
    .transform((v) => v.replace(/\s+/g, ""))
    .refine((v) => TOTP.test(v), "validation.totp"),
});

/** Disable 2FA / regenerate recovery codes: password plus a current code. */
export const confirmSchema = z.object({
  password: z.string().min(1, "validation.required").max(128, "validation.tooLong"),
  code: z
    .string()
    .transform((v) => v.replace(/\s+/g, ""))
    .refine((v) => TOTP.test(v) || RECOVERY.test(v), "validation.code"),
});

/** Delete account: password always; the 2FA code only when 2FA is on (checked by the form). */
export const deleteAccountSchema = z.object({
  password: z.string().min(1, "validation.required").max(128, "validation.tooLong"),
  code: z
    .string()
    .transform((v) => v.replace(/\s+/g, ""))
    .refine((v) => v === "" || TOTP.test(v) || RECOVERY.test(v), "validation.code"),
  confirm: z.literal(true, { error: "validation.required" }),
});

export const watchlistNameSchema = z.object({
  name: z.string().trim().min(1, "validation.required").max(50, "validation.tooLong"),
});

export const SYMBOL_RE = /^[A-Za-z0-9.-]{1,16}$/;

const PRICE_MIN = 0.01;
const PRICE_MAX = 1_000_000;
const PCT_MIN = 0.1;
const PCT_MAX = 50;

const thresholdText = z
  .string()
  .trim()
  .min(1, "validation.required")
  .regex(/^\d{1,13}([.,]\d{1,4})?$/, "validation.number")
  .transform((v) => Number(v.replace(",", ".")));

const cooldown = z.coerce
  .number({ message: "validation.number" })
  .int("validation.integer")
  .min(5, "validation.cooldownRange")
  .max(1440, "validation.cooldownRange");

function thresholdFits(condition: string, threshold: number): boolean {
  if (condition === "pct_change_up" || condition === "pct_change_down") return threshold >= PCT_MIN && threshold <= PCT_MAX;
  return threshold >= PRICE_MIN && threshold <= PRICE_MAX;
}

export const alertSchema = z
  .object({
    symbol: z
      .string()
      .trim()
      .regex(SYMBOL_RE, "validation.symbol")
      .transform((v) => v.toUpperCase()),
    condition: z.enum(ALERT_CONDITIONS as [string, ...string[]], { message: "validation.required" }),
    threshold: thresholdText,
    cooldown_minutes: cooldown,
  })
  .refine((v) => thresholdFits(v.condition, v.threshold), {
    path: ["threshold"],
    message: "validation.thresholdRange",
  });

export const alertEditSchema = z.object({
  condition: z.enum(ALERT_CONDITIONS as [string, ...string[]]),
  threshold: thresholdText,
  cooldown_minutes: cooldown,
}).refine((v) => thresholdFits(v.condition, v.threshold), {
  path: ["threshold"],
  message: "validation.thresholdRange",
});

export const profileSchema = z.object({
  display_name: displayName,
  language: z.enum(LOCALES),
  timezone: z.string().trim().min(1, "validation.required").max(64, "validation.tooLong").regex(/^[A-Za-z0-9_+\-/]+$/, "validation.timezone"),
});

export type RegisterInput = z.output<typeof registerSchema>;
export type AlertInput = z.output<typeof alertSchema>;

// --- superadmin and access requests ---------------------------------------------------------

/** /admin: the admin password plus a current authenticator code (no recovery codes here). */
export const adminUnlockSchema = z.object({
  password: z.string().min(1, "validation.required").max(256, "validation.tooLong"),
  code: z
    .string()
    .transform((v) => v.replace(/\s+/g, ""))
    .refine((v) => TOTP.test(v), "validation.totp"),
});

export const INVITE_DAY_CHOICES = ["1", "7", "14", "30", "90", "never"] as const;

export const inviteCreateSchema = z.object({
  count: z.string().trim().regex(/^(?:[1-9]|1\d|20)$/, "validation.inviteCount"),
  days: z.enum(INVITE_DAY_CHOICES),
  note: z.string().trim().max(100, "validation.tooLong"),
});

export const rejectSchema = z.object({ note: z.string().trim().max(200, "validation.tooLong") });

const TELEGRAM_USERNAME = /^@?[A-Za-z0-9_]{5,32}$/;

export const accessRequestSchema = z.object({
  name: z.string().trim().min(1, "validation.required").max(80, "validation.tooLong"),
  email,
  reason: z.string().trim().min(1, "validation.required").max(500, "validation.tooLong"),
  telegram_username: z
    .string()
    .trim()
    .refine((v) => v === "" || TELEGRAM_USERNAME.test(v), "validation.telegramUsername"),
  language: z.enum(LOCALES),
  // Honeypot: hidden from people; bots that fill every field reveal themselves.
  website: z.string().max(200),
});

export type AccessRequestInput = z.output<typeof accessRequestSchema>;

/** The body POSTed for an access request: empty optional fields left out. */
export function accessRequestBody(v: AccessRequestInput): Record<string, string> {
  const body: Record<string, string> = { name: v.name, email: v.email, reason: v.reason, language: v.language };
  if (v.telegram_username) body.telegram_username = v.telegram_username.replace(/^@/, "");
  if (v.website) body.website = v.website;
  return body;
}
