// @vitest-environment jsdom
/**
 * v1.1.1: Turnstile on sign-up and access requests (CSP included), password reset links,
 * announcements (toggle + list item) and the invite UI hidden with REGISTRATION_MODE=open.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { NextRequest, type NextResponse } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ResetPasswordForm } from "@/app/(auth)/reset-password/reset-password-form";
import { RegisterForm } from "@/app/(auth)/register/register-form";
import { RequestAccessForm } from "@/app/(auth)/request-access/request-access-form";
import { AnnouncementsToggle } from "@/app/(app)/settings/telegram-section";
import { visibleTabs } from "@/components/admin/admin-shell";
import { NotificationItem } from "@/components/notification-item";
import { announcementText } from "@/lib/alert-text";
import { ApiError } from "@/lib/api";
import { TURNSTILE_ORIGIN, buildCsp } from "@/lib/csp";
import { errorKey } from "@/lib/errors";
import { passwordResetSchema, resetTokenFromHash } from "@/lib/schemas";
import { passwordReset } from "@/lib/server/auth-handlers";
import { turnstileSiteKey } from "@/lib/server/config";
import type { Notification, User } from "@/lib/types";
import en from "@/messages/en.json";
import { proxy } from "@/proxy";

import { BACKEND, json, mockBackend, req, setEnv } from "./helpers";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn() }) }));

const SITE_KEY = "0x4AAAAAAAtestSiteKey";
type Options = Record<string, unknown> & { callback: (token: string) => void; action: string; sitekey: string };
let widgets: Options[] = [];

beforeEach(() => {
  setEnv();
  widgets = [];
  window.turnstile = {
    render: vi.fn((_el: HTMLElement, options: Record<string, unknown>) => {
      widgets.push(options as Options);
      return `w${widgets.length}`;
    }),
    remove: vi.fn(),
  };
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  push.mockReset();
  delete window.turnstile;
});

function wrap(ui: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
        {ui}
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

function fillRegister() {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "bob@example.com" } });
  fireEvent.change(screen.getByLabelText("Display name"), { target: { value: "Bob" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a-long-password" } });
  fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: "a-long-password" } });
}

function sentBody(fetchMock: ReturnType<typeof vi.fn>, call = 0): Record<string, unknown> {
  const [, init] = fetchMock.mock.calls[call] as unknown as [string, RequestInit];
  return JSON.parse(init.body as string) as Record<string, unknown>;
}

describe("CSP with Turnstile", () => {
  it("adds Cloudflare to script-src and frame-src only when a site key is set", () => {
    const off = buildCsp("abc", { dev: false, secure: true });
    expect(off).not.toContain(TURNSTILE_ORIGIN);
    expect(off).not.toContain("frame-src");
    const on = buildCsp("abc", { dev: false, secure: true, turnstile: true });
    expect(on).toMatch(/script-src 'self' 'nonce-abc' 'strict-dynamic' https:\/\/challenges\.cloudflare\.com/);
    expect(on).toContain("frame-src 'self' https://challenges.cloudflare.com");
    expect(on).toContain("frame-ancestors 'none'");
    expect(on).not.toContain("unsafe-eval");
  });

  it("proxy.ts follows TURNSTILE_SITE_KEY", () => {
    const page = () => (proxy(new NextRequest("http://site.test/register")) as NextResponse).headers.get("content-security-policy")!;
    expect(page()).not.toContain(TURNSTILE_ORIGIN);
    vi.stubEnv("TURNSTILE_SITE_KEY", SITE_KEY);
    expect(page()).toContain(`frame-src 'self' ${TURNSTILE_ORIGIN}`);
  });

  it("only passes a well-formed site key to the page", () => {
    vi.stubEnv("TURNSTILE_SITE_KEY", "");
    expect(turnstileSiteKey()).toBeNull();
    vi.stubEnv("TURNSTILE_SITE_KEY", `"><script>`);
    expect(turnstileSiteKey()).toBeNull();
    vi.stubEnv("TURNSTILE_SITE_KEY", SITE_KEY);
    expect(turnstileSiteKey()).toBe(SITE_KEY);
  });
});

describe("Turnstile on sign-up", () => {
  it("without a site key (development) there is no widget and no token", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ id: "x" }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<RegisterForm mode="open" />);
    expect(screen.queryByTestId("turnstile")).toBeNull();
    fillRegister();
    fireEvent.submit(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    expect(sentBody(fetchMock)).not.toHaveProperty("captcha_token");
    expect(window.turnstile!.render).not.toHaveBeenCalled();
  });

  it("waits for the check, sends the token, and gets a fresh one after a failure", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "x", code: "captcha_failed" }), { status: 400 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ id: "x" }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<RegisterForm mode="open" siteKey={SITE_KEY} />);
    await waitFor(() => expect(widgets).toHaveLength(1));
    expect(widgets[0]).toMatchObject({ sitekey: SITE_KEY, action: "register", language: "en" });
    const button = screen.getByRole("button", { name: "Create account" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);

    act(() => widgets[0]!.callback("token-1"));
    expect(button.disabled).toBe(false);
    fillRegister();
    fireEvent.submit(button);
    expect(await screen.findByText(en.errors.captcha_failed)).toBeTruthy();
    expect(sentBody(fetchMock).captcha_token).toBe("token-1");
    // Single-use token: the widget is mounted again and the button waits for a new one.
    await waitFor(() => expect(widgets).toHaveLength(2));
    expect(window.turnstile!.remove).toHaveBeenCalledWith("w1");
    expect(button.disabled).toBe(true);

    act(() => widgets[1]!.callback("token-2"));
    fireEvent.submit(button);
    await waitFor(() => expect(push).toHaveBeenCalledWith("/login?registered=1"));
    expect(sentBody(fetchMock, 1).captcha_token).toBe("token-2");
  });

  it("an expired token disables the button again", async () => {
    wrap(<RegisterForm mode="open" siteKey={SITE_KEY} />);
    await waitFor(() => expect(widgets).toHaveLength(1));
    act(() => widgets[0]!.callback("token-1"));
    act(() => (widgets[0]!["expired-callback"] as () => void)());
    expect((screen.getByRole("button", { name: "Create account" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("asks the widget for a language it has, else auto (Uzbek)", async () => {
    render(
      <NextIntlClientProvider locale="uz" messages={en} timeZone="UTC">
        <RegisterForm mode="open" siteKey={SITE_KEY} />
      </NextIntlClientProvider>,
    );
    await waitFor(() => expect(widgets).toHaveLength(1));
    expect(widgets[0]!.language).toBe("auto");
  });

  it("the access request form uses its own action and sends the token", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true }), { status: 202 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<RequestAccessForm siteKey={SITE_KEY} />);
    await waitFor(() => expect(widgets).toHaveLength(1));
    expect(widgets[0]!.action).toBe("access_request");
    act(() => widgets[0]!.callback("token-a"));
    fireEvent.change(screen.getByLabelText(en.access.name), { target: { value: "Ann" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "ann@example.com" } });
    fireEvent.change(screen.getByLabelText(en.access.reason, { exact: false }), { target: { value: "I follow markets." } });
    fireEvent.submit(screen.getByRole("button", { name: en.access.send }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(sentBody(fetchMock)).toMatchObject({ name: "Ann", captcha_token: "token-a" });
  });

  it("maps the new backend codes to their own messages", () => {
    for (const code of ["captcha_failed", "captcha_unavailable", "signups_paused", "reset_invalid", "password_is_email"]) {
      expect(errorKey(new ApiError(400, code, null))).toBe(`errors.${code}`);
    }
  });
});

describe("password reset", () => {
  const TOKEN = "A".repeat(43);

  it("reads only a well-formed token from the fragment", () => {
    expect(resetTokenFromHash(`#token=${TOKEN}`)).toBe(TOKEN);
    expect(resetTokenFromHash("#token=short")).toBeNull();
    expect(resetTokenFromHash("#token=<script>aaaaaaaaaaaaaaaaaaaa")).toBeNull();
    expect(resetTokenFromHash("")).toBeNull();
  });

  it("asks for matching passwords of 10+ characters", () => {
    expect(passwordResetSchema.safeParse({ password: "short", confirm: "short" }).success).toBe(false);
    expect(passwordResetSchema.safeParse({ password: "a-long-password", confirm: "other-password" }).success).toBe(false);
    expect(passwordResetSchema.safeParse({ password: "a-long-password", confirm: "a-long-password" }).success).toBe(true);
  });

  it("the BFF passes the body to the backend and rejects cross-site posts", async () => {
    const calls = mockBackend(() => new Response(null, { status: 204 }));
    const ok = await passwordReset(req("/api/auth/password-reset", { method: "POST", body: { token: TOKEN, password: "a-long-password" } }));
    expect(ok.status).toBe(204);
    expect(calls[0]!.url).toBe(`${BACKEND}/api/v1/auth/password-reset`);
    expect(JSON.parse(calls[0]!.body!)).toEqual({ token: TOKEN, password: "a-long-password" });

    const evil = await passwordReset(req("/api/auth/password-reset", { method: "POST", origin: "https://evil.test", body: {} }));
    expect(evil.status).toBe(403);
    expect(calls).toHaveLength(1);
  });

  it("passes backend errors through", async () => {
    mockBackend(() => json(400, { detail: "x", code: "reset_invalid" }));
    const res = await passwordReset(req("/api/auth/password-reset", { method: "POST", body: {} }));
    expect(res.status).toBe(400);
    expect((await res.json()).code).toBe("reset_invalid");
  });

  it("the page takes the token from the link, drops it from the address bar and sends it", async () => {
    window.history.replaceState(null, "", `/reset-password#token=${TOKEN}`);
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<ResetPasswordForm />);
    const field = await screen.findByLabelText("New password");
    expect(window.location.hash).toBe("");
    fireEvent.change(field, { target: { value: "a-long-password" } });
    fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: "a-long-password" } });
    fireEvent.submit(screen.getByRole("button", { name: en.auth.resetButton }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/login?reset=1"));
    const [url] = fetchMock.mock.calls[0] as unknown as [string];
    expect(url).toBe("/api/auth/password-reset");
    expect(sentBody(fetchMock)).toEqual({ token: TOKEN, password: "a-long-password" });
  });

  it("without a token the page explains and shows no form", async () => {
    window.history.replaceState(null, "", "/reset-password");
    wrap(<ResetPasswordForm />);
    expect(await screen.findByText(en.auth.resetMissing)).toBeTruthy();
    expect(screen.queryByLabelText("New password")).toBeNull();
  });
});

describe("announcements", () => {
  const base: Notification = {
    id: 1,
    alert_id: null,
    channel: "telegram",
    message: "fallback",
    data: { type: "announcement", v: 1, text: "Maintenance tonight\n22:00 KST" },
    status: "sent",
    created_at: "2026-12-11T00:00:00Z",
    sent_at: null,
    read_at: null,
  };

  it("recognises announcement data only", () => {
    expect(announcementText(base.data)).toBe("Maintenance tonight\n22:00 KST");
    expect(announcementText({ type: "announcement", text: " " })).toBeNull();
    expect(announcementText({ symbol: "AAPL" })).toBeNull();
    expect(announcementText(null)).toBeNull();
  });

  it("shows an announcement as text (never as HTML)", () => {
    wrap(
      <ul>
        <NotificationItem n={{ ...base, data: { type: "announcement", text: "<b>hi</b>" } }} timeZone="UTC" />
      </ul>,
    );
    expect(screen.getByText(`${en.notifications.announcement}:`)).toBeTruthy();
    expect(screen.getByText("<b>hi</b>")).toBeTruthy();
    expect(document.querySelector("li b")).toBeNull();
  });

  it("the Settings toggle saves announcements_enabled", async () => {
    const user = { announcements_enabled: true } as User;
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ...user, announcements_enabled: false }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<AnnouncementsToggle user={user} />);
    const box = screen.getByTestId("announcements-toggle") as HTMLInputElement;
    expect(box.checked).toBe(true);
    fireEvent.click(box);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/bff/users/me");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(init.body as string)).toEqual({ announcements_enabled: false });
    expect(await screen.findByText(en.settings.announcementsSaved)).toBeTruthy();
  });
});

describe("open registration hides the invite UI", () => {
  it("drops the Invites tab in open mode, unless you are on that page", () => {
    const hrefs = (mode: string | undefined, path = "/admin") => visibleTabs(mode, path).map((t) => t.href);
    expect(hrefs("invite")).toContain("/admin/invites");
    expect(hrefs(undefined)).toContain("/admin/invites");
    expect(hrefs("open")).not.toContain("/admin/invites");
    expect(hrefs("open", "/admin/invites")).toContain("/admin/invites");
  });
});
