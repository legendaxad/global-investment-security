// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { PriceChange } from "@/components/market";
import { NotificationItem } from "@/components/notification-item";
import en from "@/messages/en.json";
import type { Notification } from "@/lib/types";

afterEach(cleanup);

function wrap(ui: ReactNode, locale = "en") {
  return render(
    <NextIntlClientProvider locale={locale} messages={en} timeZone="UTC">
      {ui}
    </NextIntlClientProvider>,
  );
}

describe("PriceChange", () => {
  it("says up/down in words, not only in colour", () => {
    const { container } = wrap(<PriceChange change={1.5} pct={0.75} />);
    expect(container.textContent).toBe("up +1.50(+0.75%)");
    expect(container.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true");
    cleanup();
    expect(wrap(<PriceChange change={-2} pct={-1} />).container.textContent).toContain("down");
  });
});

describe("NotificationItem", () => {
  const base: Notification = {
    id: 1,
    alert_id: null,
    channel: "telegram",
    message: "Stored English text",
    data: { symbol: "MSFT", condition: "price_below", threshold: "400", price: 390.5, change_pct: -1.1 },
    status: "sent",
    created_at: "2026-12-04T21:00:00Z",
    sent_at: null,
    read_at: null,
  };

  it("renders from structured data", () => {
    wrap(<ul><NotificationItem n={base} timeZone="UTC" /></ul>);
    expect(screen.getByText(/MSFT is \$390\.50, below your alert at \$400\.00/)).toBeTruthy();
    expect(screen.queryByText(/Stored English text/)).toBeNull();
  });

  it("shows expired ones greyed out with their status", () => {
    const { container } = wrap(<ul><NotificationItem n={{ ...base, data: null, status: "expired" }} timeZone="UTC" /></ul>);
    const li = container.querySelector("li")!;
    expect(li.className).toContain("opacity-60");
    expect(li.textContent).toContain("Stored English text");
    expect(li.textContent).toContain("Expired (not sent)");
  });
});
