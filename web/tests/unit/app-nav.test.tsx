// @vitest-environment jsdom
/** The app navbar: GIS logo → dashboard, Markets / My portfolio dropdowns, profile menu. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AppNav } from "@/components/app-nav";
import { meKey } from "@/lib/hooks";
import type { User } from "@/lib/types";
import en from "@/messages/en.json";

const nav = vi.hoisted(() => ({ pathname: "/dashboard" }));
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn() }),
}));

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ items: [] }), { headers: { "content-type": "application/json" } })));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  nav.pathname = "/dashboard";
});

function renderNav(me: Partial<User>) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(meKey, { email: "dana@example.com", display_name: "Dana", ...me });
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
        <AppNav />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

const main = () => screen.getAllByRole("navigation", { name: "Main navigation" })[0]!;

describe("AppNav", () => {
  it("the GIS logo is the dashboard link; there is no separate Dashboard item", () => {
    renderNav({});
    const logo = screen.getByRole("link", { name: /GIS/ });
    expect(logo.getAttribute("href")).toBe("/dashboard");
    expect(logo.getAttribute("aria-current")).toBe("page");
    expect(within(main()).queryByRole("link", { name: "Dashboard" })).toBeNull();
  });

  it("groups pages under Markets and My portfolio, opened one at a time", () => {
    renderNav({ paper_trading: true });
    const links = () => within(main()).queryAllByRole("link").map((a) => a.textContent);
    expect(links()).toEqual(["Search", "AI assistant", "Community"]);

    fireEvent.click(within(main()).getByRole("button", { name: /Markets/ }));
    expect(links()).toEqual(["Search", "AI assistant", "Community", "Compare", "Dividends", "Leaderboard"]);

    fireEvent.click(within(main()).getByRole("button", { name: /My portfolio/ }));
    expect(links()).toEqual(["Search", "AI assistant", "Community", "Paper trading", "Watchlists", "Alerts"]);

    fireEvent.keyDown(document, { key: "Escape" });
    expect(links()).toEqual(["Search", "AI assistant", "Community"]);
  });

  it("hides the simulator pages when paper trading is off", () => {
    renderNav({ paper_trading: false });
    fireEvent.click(within(main()).getByRole("button", { name: /Markets/ }));
    expect(within(main()).queryByRole("link", { name: "Leaderboard" })).toBeNull();
    fireEvent.click(within(main()).getByRole("button", { name: /My portfolio/ }));
    expect(within(main()).queryByRole("link", { name: "Paper trading" })).toBeNull();
  });

  it("marks the group of the current page; the leaderboard is not the Paper trading page", () => {
    nav.pathname = "/paper/leaderboard";
    renderNav({ paper_trading: true });
    expect(screen.getByRole("link", { name: /GIS/ }).getAttribute("aria-current")).toBeNull();
    fireEvent.click(within(main()).getByRole("button", { name: /Markets/ }));
    expect(screen.getByRole("link", { name: "Leaderboard" }).getAttribute("aria-current")).toBe("page");
    fireEvent.click(within(main()).getByRole("button", { name: /My portfolio/ }));
    expect(screen.getByRole("link", { name: "Paper trading" }).getAttribute("aria-current")).toBeNull();
  });

  it("the profile menu holds Profile, Settings, Language and Log out (Admin for the superadmin)", () => {
    renderNav({ is_superadmin: true });
    expect(screen.queryByRole("button", { name: "Log out" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Account menu" }));
    const menu = document.getElementById("nav-menu-account")!;
    expect(within(menu).getByText("dana@example.com")).toBeTruthy();
    expect(within(menu).getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Profile", "/settings#profile"],
      ["Settings", "/settings"],
      ["Admin", "/admin"],
    ]);
    expect(within(menu).getByLabelText("Language")).toBeTruthy();
    expect(within(menu).getByRole("button", { name: "Log out" })).toBeTruthy();

    fireEvent.pointerDown(document.body); // a click outside closes it
    expect(document.getElementById("nav-menu-account")).toBeNull();
  });
});
