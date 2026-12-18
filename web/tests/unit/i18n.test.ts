import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import en from "@/messages/en.json";
import ko from "@/messages/ko.json";
import ru from "@/messages/ru.json";
import uz from "@/messages/uz.json";
import { loadMessages, mergeMessages } from "@/lib/messages";
import { LOCALES } from "@/lib/locales";

type Tree = { [k: string]: string | Tree };

function keys(tree: Tree, prefix = ""): string[] {
  return Object.entries(tree).flatMap(([k, v]) => (typeof v === "string" ? [`${prefix}${k}`] : keys(v, `${prefix}${k}.`)));
}

const ARGS = { name: "X", count: 3, symbol: "AAPL", price: "$1", change: "+1", pct: "1%", threshold: "$2", changePct: "+1%", query: "q", time: "t", page: "p", current: "c", range: "1Y", value: "v", summary: "s", direction: "up", date: "d", email: (c: unknown) => c, minutes: 5, seconds: "07", pages: 4, who: "w", action: "Bought", qty: "2", amount: "$2", fee: "$1", pnl: "+$1", side: "buy", reason: "r", cash: "$100", delay: 15, rate: 0.1, min: "$1", max: 4, symbols: "AAPL, MSFT", rank: 2 };

describe("message catalogs", () => {
  it.each([["uz", uz], ["ko", ko], ["ru", ru]])("%s has exactly the English keys", (_, catalog) => {
    expect(keys(catalog as Tree).sort()).toEqual(keys(en as Tree).sort());
  });

  it.each(LOCALES)("every %s message formats without error", async (locale) => {
    const messages = await loadMessages(locale);
    const errors: string[] = [];
    const t = createTranslator({ locale, messages, onError: (e) => errors.push(e.message) });
    for (const key of keys(messages as unknown as Tree)) {
      expect(t(key as never, ARGS as never)).not.toBe("");
    }
    expect(errors).toEqual([]);
  });

  it("a missing key falls back to English instead of crashing", () => {
    const partial = mergeMessages(en as Tree, { common: { save: "Saqlash" } }) as Tree;
    const t = createTranslator({ locale: "uz", messages: partial });
    expect(t("common.save" as never)).toBe("Saqlash");
    expect(t("common.cancel" as never)).toBe("Cancel");
  });

  it("the site disclaimer is present in every language", () => {
    for (const catalog of [en, uz, ko, ru]) expect(catalog.common.disclaimer.length).toBeGreaterThan(20);
  });
});
