import { describe, expect, it } from "vitest";

import { direction, formatChange, formatCompact, formatDate, formatDateTime, formatPercent, formatPrice } from "@/lib/format";
import { negotiate } from "@/lib/locales";

// Intl uses (narrow) no-break spaces; compare with plain spaces.
const n = (s: string) => s.replace(/[  ]/g, " ");

describe("prices, changes, percentages per locale", () => {
  it.each([
    ["en", "$1,234.50", "$0.5432", "-0.98", "+1.25%"],
    ["uz", "1 234,50 US$", "0,5432 US$", "-0,98", "+1,25%"],
    ["ko", "US$1,234.50", "US$0.5432", "-0.98", "+1.25%"],
    ["ru", "1 234,50 $", "0,5432 $", "-0,98", "+1,25 %"],
  ])("%s", (locale, price, small, change, pct) => {
    expect(n(formatPrice(1234.5, locale))).toBe(price);
    expect(n(formatPrice(0.5432, locale))).toBe(small); // 4 decimals below $1
    expect(n(formatChange(-0.98, locale))).toBe(change);
    expect(n(formatPercent(1.25, locale))).toBe(pct);
  });

  it("zero has no sign, missing values show a dash", () => {
    expect(formatChange(0, "en")).toBe("0.00");
    expect(formatPercent(0, "en")).toBe("0.00%");
    for (const v of [null, undefined, Number.NaN]) {
      expect(formatPrice(v, "en")).toBe("—");
      expect(formatPercent(v, "ru")).toBe("—");
      expect(formatCompact(v, "ko")).toBe("—");
    }
  });

  it("unknown locales fall back to English", () => {
    expect(formatPrice(5, "fr")).toBe("$5.00");
  });
});

describe("big numbers", () => {
  it.each([
    ["en", "$5.03T", "1.5M"],
    ["uz", "5,03 trln US$", "1,5 mln"],
    ["ko", "US$5.03조", "150만"],
    ["ru", "5,03 трлн $", "1,5 млн"],
  ])("%s", (locale, cap, plain) => {
    expect(n(formatCompact(5_026_245_752_489.58, locale, "USD"))).toBe(cap);
    expect(n(formatCompact(1_500_000, locale))).toBe(plain);
  });
});

describe("dates in the user's time zone", () => {
  const ts = "2026-12-04T21:00:00Z"; // US close = next morning in Seoul
  it.each([
    ["en", "Asia/Seoul", "Dec 5, 2026, 6:00 AM (GMT+9)"],
    ["uz", "Asia/Seoul", "5-dek, 2026, 06:00 (GMT+9)"],
    ["ko", "Asia/Seoul", "2026. 12. 5. 오전 6:00 (GMT+9)"],
    ["ru", "Asia/Seoul", "5 дек. 2026 г., 06:00 (GMT+9)"],
    ["en", "America/New_York", "Dec 4, 2026, 4:00 PM (EST)"],
  ])("%s %s", (locale, tz, expected) => {
    expect(n(formatDateTime(ts, locale, tz))).toBe(expected);
  });

  it("bad zones and dates don't crash", () => {
    expect(n(formatDateTime(ts, "en", "Mars/Olympus"))).toBe("Dec 4, 2026, 9:00 PM (UTC)");
    expect(formatDateTime("not a date", "en", "UTC")).toBe("—");
    expect(formatDate(null, "en")).toBe("—");
  });
});

it("direction drives the arrow icon", () => {
  expect([direction(1), direction(-0.1), direction(0), direction(null)]).toEqual(["up", "down", "flat", "flat"]);
});

it("negotiates the browser language", () => {
  expect(negotiate("uz-UZ,uz;q=0.9,en;q=0.8")).toBe("uz");
  expect(negotiate("fr-FR,ko;q=0.5,en;q=0.4")).toBe("ko");
  expect(negotiate("de,fr")).toBe("en");
  expect(negotiate("ru;q=0, en")).toBe("en");
  expect(negotiate(null)).toBe("en");
});
