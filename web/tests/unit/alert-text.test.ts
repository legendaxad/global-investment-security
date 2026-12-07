import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import { alertSummary } from "@/lib/alert-summary";
import { alertText, parseAlertData } from "@/lib/alert-text";
import { loadMessages } from "@/lib/messages";
import type { Locale } from "@/lib/locales";

const n = (s: string) => s.replace(/[  ]/g, " ");

async function render(locale: Locale, notification: { message: string; data: unknown }) {
  const t = createTranslator({ locale, messages: await loadMessages(locale), namespace: "alertText" });
  return n(alertText(notification, (k, v) => t(k as never, v as never), locale));
}

// Exactly what the backend stores (threshold is a Decimal string).
const DATA = { v: 1, symbol: "AAPL", condition: "price_above", threshold: "200.0000", price: 201.3, change_pct: 1.2 };
const MESSAGE = "AAPL is $201.30, above your alert at $200.00 (+1.2% today). Delayed data. Not financial advice.";

describe("alert notifications from structured data", () => {
  it.each([
    ["en", MESSAGE],
    ["uz", "AAPL narxi 201,30 US$, ogohlantirishingizdagi 200,00 US$ dan yuqori (bugun +1,2%). Kechiktirilgan ma’lumot. Moliyaviy maslahat emas."],
    ["ko", "AAPL 현재 US$201.30, 알림 기준 US$200.00 이상입니다 (오늘 +1.2%). 지연된 데이터입니다. 투자 조언이 아닙니다."],
    ["ru", "AAPL стоит 201,30 $, выше вашего порога 200,00 $ (+1,2 % за день). Данные с задержкой. Не является финансовым советом."],
  ] as const)("price_above in %s", async (locale, expected) => {
    expect(await render(locale, { message: MESSAGE, data: DATA })).toBe(expected);
  });

  it.each([
    ["en", "AAPL is down 3.4% today (at $338.12), past your -3.0% alert. Delayed data. Not financial advice."],
    ["uz", "AAPL bugun 3,4% tushdi (338,12 US$), -3,0% ogohlantirishingizdan oshdi. Kechiktirilgan ma’lumot. Moliyaviy maslahat emas."],
    ["ko", "AAPL 오늘 3.4% 하락했습니다(현재 US$338.12). 알림 기준 -3.0%을(를) 넘었습니다. 지연된 데이터입니다. 투자 조언이 아닙니다."],
    ["ru", "AAPL упал на 3,4 % за день (сейчас 338,12 $) и превысил ваш порог -3,0 %. Данные с задержкой. Не является финансовым советом."],
  ] as const)("pct_change_down in %s", async (locale, expected) => {
    const data = { symbol: "AAPL", condition: "pct_change_down", threshold: "3", price: 338.12, change_pct: -3.4 };
    expect(await render(locale, { message: "x", data })).toBe(expected);
  });

  it("works without change_pct and for every condition", async () => {
    for (const condition of ["price_above", "price_below", "pct_change_up", "pct_change_down"]) {
      for (const locale of ["en", "uz", "ko", "ru"] as const) {
        const text = await render(locale, { message: "x", data: { ...DATA, condition, change_pct: null } });
        expect(text.startsWith("AAPL")).toBe(true);
        expect(text).not.toContain("{");
      }
    }
  });

  it.each([
    ["no data", null],
    ["empty", {}],
    ["unknown condition", { ...DATA, condition: "moon" }],
    ["bad price", { ...DATA, price: "lots" }],
    ["bad change", { ...DATA, change_pct: "x" }],
    ["no symbol", { ...DATA, symbol: "" }],
  ])("falls back to the stored message (%s)", async (_, data) => {
    expect(await render("ru", { message: "Old plain text", data })).toBe("Old plain text");
  });

  it("parses Decimal strings", () => {
    expect(parseAlertData(DATA)).toEqual({ symbol: "AAPL", condition: "price_above", threshold: 200, price: 201.3, change_pct: 1.2 });
  });

  it("alert summaries are localised", async () => {
    const t = createTranslator({ locale: "ko", messages: await loadMessages("ko"), namespace: "alerts.summary" });
    expect(n(alertSummary({ symbol: "AAPL", condition: "pct_change_up", threshold: 3 }, (k, v) => t(k as never, v as never), "ko"))).toBe("AAPL 오늘 3.0% 상승");
  });
});
