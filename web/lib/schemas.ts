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
