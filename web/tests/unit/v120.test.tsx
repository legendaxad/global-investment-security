// @vitest-environment jsdom
/**
 * v1.2.0: paper trading (virtual money only) and self-service "Forgot password?".
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createTranslator, NextIntlClientProvider } from "next-intl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ForgotPasswordForm } from "@/app/(auth)/forgot-password/forgot-password-form";
import { NotificationItem } from "@/components/notification-item";
import { PaperTicket, parseQty } from "@/components/paper-ticket";
import { ApiError } from "@/lib/api";
import { gate, isProtected } from "@/lib/auth-gate";
import { errorKey } from "@/lib/errors";
import { newClientOrderId, paperText, parsePaperData } from "@/lib/paper-text";
import { forgotPasswordSchema } from "@/lib/schemas";
import { forgotPassword } from "@/lib/server/auth-handlers";
import { allowedBackendPath } from "@/lib/server/allowlist";
import type { Notification, PaperEstimate, PaperPortfolio } from "@/lib/types";
import en from "@/messages/en.json";
import ru from "@/messages/ru.json";

import { BACKEND, json, mockBackend, req, setEnv } from "./helpers";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }) }));

beforeEach(() => setEnv());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  delete window.turnstile;
});

function wrap(ui: React.ReactNode, messages: typeof en = en, locale = "en") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale={locale} messages={messages} timeZone="UTC">
        {ui}
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

function body(init: RequestInit | undefined): Record<string, unknown> {
  return JSON.parse((init?.body as string) ?? "{}") as Record<string, unknown>;
}

const FILLED = {
  type: "paper_fill", v: 1, order_id: 7, symbol: "AAPL", side: "sell", qty: 5, status: "filled",
  price: "199.9000", amount: "999.50", fee: "1.00", realized_pnl: "-12.34", reason: null,
};

describe("paper trading: routes and gate", () => {
  it("the BFF allows exactly the paper routes", () => {
    expect(allowedBackendPath("GET", ["paper", "portfolio"])).toBe("paper/portfolio");
    expect(allowedBackendPath("GET", ["paper", "status"])).toBe("paper/status");
    expect(allowedBackendPath("POST", ["paper", "orders", "preview"])).toBe("paper/orders/preview");
    expect(allowedBackendPath("POST", ["paper", "orders"])).toBe("paper/orders");
    expect(allowedBackendPath("GET", ["paper", "orders"])).toBe("paper/orders");
    expect(allowedBackendPath("DELETE", ["paper", "orders", "42"])).toBe("paper/orders/42");
    expect(allowedBackendPath("POST", ["paper", "portfolio", "reset"])).toBe("paper/portfolio/reset");
    expect(allowedBackendPath("DELETE", ["paper", "orders", "abc"])).toBeNull();
    expect(allowedBackendPath("PUT", ["paper", "portfolio"])).toBeNull();
    expect(allowedBackendPath("DELETE", ["paper", "portfolio"])).toBeNull();
  });

  it("/paper needs a session", () => {
    expect(isProtected("/paper")).toBe(true);
    expect(isProtected("/paper/orders")).toBe(true);
    expect(gate({ pathname: "/paper", search: "", hasAccess: false, hasSession: false })).toBe("/login?next=%2Fpaper");
  });

  it("maps every paper error code to its own message", () => {
    for (const code of ["paper_disabled", "paper_insufficient_cash", "paper_reset_limit", "paper_order_not_pending"]) {
      expect(errorKey(new ApiError(409, code, null))).toBe(`errors.${code}`);
    }
  });

  it("accepts whole shares only", () => {
    expect(parseQty("10", 1000)).toBe(10);
    expect(parseQty(" 3 ", 1000)).toBe(3);
    for (const bad of ["0", "-1", "1.5", "1e3", "", "abc", "1001"]) expect(parseQty(bad, 1000)).toBeNull();
  });

  it("makes a fresh, well-formed client order id per ticket", () => {
    const a = newClientOrderId();
    expect(a).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(newClientOrderId()).not.toBe(a);
  });
});

describe("paper notifications", () => {
  const t = (messages: typeof en, locale: string) => {
    const tr = createTranslator({ locale, messages, namespace: "paperText" });
    return (key: string, values?: Record<string, string>) => tr(key as never, values as never);
  };

  it("parses only well-formed paper data", () => {
    expect(parsePaperData(FILLED)?.realized_pnl).toBe(-12.34);
    expect(parsePaperData({ ...FILLED, type: "announcement" })).toBeNull();
    expect(parsePaperData({ ...FILLED, side: "short" })).toBeNull();
    expect(parsePaperData({ ...FILLED, price: null })).toBeNull();
  });

  it("renders fills, rejects and expiries in the user's language, always as a simulation", () => {
    const filled = paperText({ message: "x", data: FILLED }, t(en, "en"), "en");
    expect(filled).toContain("Sold 5 AAPL at $199.90 (virtual)");
    expect(filled).toContain("Realized P&L −$12.34");
    expect(filled.endsWith(en.paperText.footer)).toBe(true);

    const rejected = paperText({ message: "x", data: { ...FILLED, side: "buy", status: "rejected", price: null, amount: null, fee: null, reason: "insufficient_cash" } }, t(en, "en"), "en");
    expect(rejected).toContain("rejected: not enough virtual cash");

    const ruText = paperText({ message: "x", data: { ...FILLED, status: "expired" } }, t(ru as typeof en, "ru"), "ru");
    expect(ruText).toContain(ru.paperText.footer);
    expect(paperText({ message: "stored", data: { type: "paper_fill" } }, t(en, "en"), "en")).toBe("stored");
  });

  it("shows paper notifications in the list", () => {
    const n: Notification = { id: 1, alert_id: null, channel: "telegram", message: "fallback", data: FILLED, status: "sent", created_at: "2026-12-11T00:00:00Z", sent_at: null, read_at: null };
    wrap(<ul><NotificationItem n={n} timeZone="UTC" /></ul>);
    expect(screen.getByText(/Sold 5 AAPL/)).toBeTruthy();
  });
});

const PORTFOLIO = {
  id: "p1", created_at: "2026-12-11T00:00:00Z", starting_cash: 100000, cash: 100000, reserved_cash: 0, available_cash: 100000,
  positions_value: 0, equity: 100000, realized_pnl: 0, unrealized_pnl: 0, total_pnl: 0, total_pnl_pct: 0, positions: [],
  pending_orders: [], market: { is_open: true, closes_at: "2026-12-11T21:00:00Z", next_open: null }, resets_left: 3, next_reset_at: null,
  rules: { starting_cash: 100000, fill_delay_minutes: 15, fee_rate: 0.001, fee_min: 1, slippage_bps: 5, reserve_buffer: 0.05, max_positions: 30, max_pending_orders: 20, max_orders_per_day: 50, max_qty: 1000000, resets_per_30_days: 3, order_expiry_trading_days: 5 },
  notice: "",
} satisfies PaperPortfolio;

const ESTIMATE = {
  symbol: "AAPL", name: "Apple", side: "buy", qty: 10, quote_price: 200, price: 200.1, amount: 2001, fee: 2.0, total: 2003,
  reserve: 2103.15, quote_as_of: "2026-12-11T15:00:00Z", quote_stale: false, fill_after: "2026-12-11T15:15:00Z", market_open: true, notice: "",
} satisfies PaperEstimate;

describe("order ticket", () => {
  it("estimate → simulation confirmation → place, with one client order id", async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/bff/paper/portfolio") return new Response(JSON.stringify(PORTFOLIO));
      if (url === "/api/bff/paper/orders/preview") return new Response(JSON.stringify(ESTIMATE));
      if (url === "/api/bff/paper/orders") return new Response(JSON.stringify({ id: 1, status: "pending", fill_after: ESTIMATE.fill_after, ...body(init) }), { status: 201 });
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);
    wrap(<PaperTicket symbol="AAPL" />);
    expect(screen.getByTestId("simulation-banner").textContent).toContain(en.paper.banner);
    fireEvent.change(screen.getByLabelText(en.paper.quantity), { target: { value: "10" } });
    fireEvent.submit(screen.getByRole("button", { name: en.paper.preview }));

    expect(await screen.findByText(en.paper.confirmTitle)).toBeTruthy();
    expect(screen.getByTestId("paper-estimate").textContent).toContain("$2.00"); // the fee
    const preview = fetchMock.mock.calls.find(([u]) => u === "/api/bff/paper/orders/preview")!;
    expect(body(preview[1])).toEqual({ symbol: "AAPL", side: "buy", qty: 10 });

    await act(async () => fireEvent.click(screen.getByRole("button", { name: en.paper.place })));
    await waitFor(() => expect(screen.getByText(/Simulated order placed/)).toBeTruthy());
    const placed = fetchMock.mock.calls.filter(([u]) => u === "/api/bff/paper/orders");
    expect(placed).toHaveLength(1);
    const sent = body(placed[0]![1]);
    expect(sent).toMatchObject({ symbol: "AAPL", side: "buy", qty: 10 });
    expect(String(sent.client_order_id)).toMatch(/^web-[0-9a-f]{24}$/);
  });

  it("rejects a bad quantity without calling the backend", async () => {
    const fetchMock = vi.fn<(url: string) => Promise<Response>>(async () => new Response(JSON.stringify(PORTFOLIO)));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<PaperTicket symbol="AAPL" />);
    fireEvent.change(screen.getByLabelText(en.paper.quantity), { target: { value: "1.5" } });
    fireEvent.submit(screen.getByRole("button", { name: en.paper.preview }));
    expect(await screen.findByText(en.errors.paper_bad_qty)).toBeTruthy();
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes("preview"))).toBe(false);
  });
});

describe("forgot password", () => {
  it("validates the email", () => {
    expect(forgotPasswordSchema.safeParse({ email: "x" }).success).toBe(false);
    expect(forgotPasswordSchema.safeParse({ email: "ann@example.com" }).success).toBe(true);
  });

  it("the BFF passes the request through and rejects cross-site posts", async () => {
    const calls = mockBackend(() => json(202, { detail: "accepted" }));
    const ok = await forgotPassword(req("/api/auth/forgot-password", { method: "POST", body: { email: "ann@example.com" } }));
    expect(ok.status).toBe(202);
    expect(calls[0]!.url).toBe(`${BACKEND}/api/v1/auth/forgot-password`);
    const evil = await forgotPassword(req("/api/auth/forgot-password", { method: "POST", origin: "https://evil.test", body: {} }));
    expect(evil.status).toBe(403);
    expect(calls).toHaveLength(1);
  });

  it("shows the same answer after sending, and uses its own Turnstile action", async () => {
    const widgets: Array<{ action: string; callback: (t: string) => void }> = [];
    window.turnstile = {
      render: vi.fn((_el: HTMLElement, o: Record<string, unknown>) => {
        widgets.push(o as never);
        return "w1";
      }),
      remove: vi.fn(),
    };
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ detail: "accepted" }), { status: 202 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<ForgotPasswordForm siteKey="0x4AAAAAAAtestSiteKey" />);
    await waitFor(() => expect(widgets).toHaveLength(1));
    expect(widgets[0]!.action).toBe("forgot_password");
    act(() => widgets[0]!.callback("token-f"));
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ann@example.com" } });
    fireEvent.submit(screen.getByRole("button", { name: en.auth.forgotButton }));
    expect(await screen.findByText(en.auth.forgotDone)).toBeTruthy();
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/auth/forgot-password");
    expect(body(init)).toEqual({ email: "ann@example.com", captcha_token: "token-f" });
  });
});
