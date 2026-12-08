import { describe, expect, it } from "vitest";

import { alertSchema, confirmSchema, deleteAccountSchema, inviteRegisterSchema, loginCodeSchema, loginSchema, profileSchema, registerSchema, totpSchema, watchlistNameSchema } from "@/lib/schemas";

function errors(result: { success: boolean; error?: { issues: Array<{ path: PropertyKey[]; message: string }> } }) {
  // First message per field, exactly like lib/zod-resolver.ts shows it.
  const out: Record<string, string> = {};
  for (const i of result.error?.issues ?? []) out[i.path.join(".")] ??= i.message;
  return out;
}

describe("register", () => {
  const ok = { email: "  Alice@Example.com ", display_name: " Alice ", password: "a-long-password", confirm: "a-long-password" };
  it("accepts and trims", () => {
    const r = registerSchema.safeParse(ok);
    expect(r.success && r.data.display_name).toBe("Alice");
  });
  it.each([
    [{ email: "nope" }, "email", "validation.email"],
    [{ password: "short", confirm: "short" }, "password", "validation.passwordMin"],
    [{ confirm: "different-password" }, "confirm", "validation.passwordsDiffer"],
    [{ display_name: "   " }, "display_name", "validation.required"],
    [{ display_name: "x".repeat(61) }, "display_name", "validation.tooLong"],
    [{ email: "alice@example.com", password: "alice@example.com", confirm: "alice@example.com" }, "password", "validation.passwordIsEmail"],
  ])("rejects %j", (patch, field, message) => {
    expect(errors(registerSchema.safeParse({ ...ok, ...patch }))[field]).toBe(message);
  });
});

describe("register by invitation", () => {
  const ok = { email: "bob@example.com", display_name: "Bob", password: "a-long-password", confirm: "a-long-password" };
  it("requires the invite code only in invite mode", () => {
    expect(registerSchema.safeParse(ok).success).toBe(true);
    expect(errors(inviteRegisterSchema.safeParse(ok)).invite_code).toBe("validation.required");
    expect(errors(inviteRegisterSchema.safeParse({ ...ok, invite_code: "   " })).invite_code).toBe("validation.required");
    const r = inviteRegisterSchema.safeParse({ ...ok, invite_code: " k7qm-3xta-9hwr-pz4c " });
    expect(r.success && r.data.invite_code).toBe("k7qm-3xta-9hwr-pz4c");
    expect(errors(inviteRegisterSchema.safeParse({ ...ok, invite_code: "x".repeat(41) })).invite_code).toBe("validation.tooLong");
  });
});

it("login requires both fields", () => {
  expect(errors(loginSchema.safeParse({ email: "a@b.co", password: "" })).password).toBe("validation.required");
  expect(loginSchema.safeParse({ email: "a@b.co", password: "x" }).success).toBe(true);
});

describe("2FA codes", () => {
  it.each(["123456", " 123 456 ", "ABCD-2345", "abcd2345"])("login accepts %j", (code) => {
    expect(loginCodeSchema.safeParse({ code }).success).toBe(true);
  });
  it.each(["12345", "1234567", "ABCD-234", "<script>", ""])("login rejects %j", (code) => {
    expect(loginCodeSchema.safeParse({ code }).success).toBe(false);
  });
  it("setup verify needs exactly 6 digits", () => {
    expect(totpSchema.safeParse({ code: "123456" }).success).toBe(true);
    expect(totpSchema.safeParse({ code: "ABCD-2345" }).success).toBe(false);
  });
  it("disable needs a password and a code", () => {
    expect(Object.keys(errors(confirmSchema.safeParse({ password: "", code: "1" })))).toEqual(["password", "code"]);
  });
});

describe("alerts", () => {
  const ok = { symbol: " aapl ", condition: "price_above", threshold: "200.50", cooldown_minutes: "60" };
  it("normalises symbol and numbers", () => {
    expect(alertSchema.parse(ok)).toEqual({ symbol: "AAPL", condition: "price_above", threshold: 200.5, cooldown_minutes: 60 });
    expect(alertSchema.parse({ ...ok, threshold: "3,5", condition: "pct_change_up" }).threshold).toBe(3.5);
  });
  it.each([
    [{ symbol: "AA PL" }, "symbol", "validation.symbol"],
    [{ symbol: "../etc" }, "symbol", "validation.symbol"],
    [{ threshold: "abc" }, "threshold", "validation.number"],
    [{ threshold: "-5" }, "threshold", "validation.number"],
    [{ threshold: "0" }, "threshold", "validation.thresholdRange"],
    [{ threshold: "2000000" }, "threshold", "validation.thresholdRange"],
    [{ threshold: "60", condition: "pct_change_down" }, "threshold", "validation.thresholdRange"],
    [{ threshold: "0.05", condition: "pct_change_up" }, "threshold", "validation.thresholdRange"],
    [{ cooldown_minutes: "4" }, "cooldown_minutes", "validation.cooldownRange"],
    [{ cooldown_minutes: "1441" }, "cooldown_minutes", "validation.cooldownRange"],
    [{ cooldown_minutes: "7.5" }, "cooldown_minutes", "validation.integer"],
    [{ condition: "buy" }, "condition", "validation.required"],
  ])("rejects %j", (patch, field, message) => {
    expect(errors(alertSchema.safeParse({ ...ok, ...patch }))[field]).toBe(message);
  });
});

it("watchlist names and profile", () => {
  expect(watchlistNameSchema.parse({ name: "  Tech  " })).toEqual({ name: "Tech" });
  expect(watchlistNameSchema.safeParse({ name: "x".repeat(51) }).success).toBe(false);
  expect(profileSchema.safeParse({ display_name: "A", language: "uz", timezone: "Asia/Tashkent" }).success).toBe(true);
  expect(errors(profileSchema.safeParse({ display_name: "A", language: "fr", timezone: "UTC" })).language).toBeTruthy();
  expect(errors(profileSchema.safeParse({ display_name: "A", language: "en", timezone: "<x>" })).timezone).toBe("validation.timezone");
});

describe("delete account", () => {
  it("needs the password and the confirmation tick; the code is optional but must be valid", () => {
    expect(deleteAccountSchema.safeParse({ password: "pw", code: "", confirm: true }).success).toBe(true);
    expect(deleteAccountSchema.safeParse({ password: "pw", code: "123 456", confirm: true }).data?.code).toBe("123456");
    expect(errors(deleteAccountSchema.safeParse({ password: "", code: "", confirm: false }))).toEqual({
      password: "validation.required",
      confirm: "validation.required",
    });
    expect(errors(deleteAccountSchema.safeParse({ password: "pw", code: "12", confirm: true }))).toEqual({ code: "validation.code" });
  });
});
