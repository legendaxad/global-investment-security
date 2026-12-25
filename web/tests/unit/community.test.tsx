// @vitest-environment jsdom
/** Community: composer, posts, comments, reporting, profile settings, public profile, the BFF allowlist. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CommunityProfileView } from "@/app/(app)/community/profile/profile-view";
import { UserView } from "@/app/(app)/u/[nickname]/user-view";
import { ReportsView } from "@/components/admin/reports-view";
import { StockDiscussion } from "@/components/community";
import { isProtected } from "@/lib/auth-gate";
import { allowedBackendPath } from "@/lib/server/allowlist";
import type { CommunityPost, CommunityProfile, MyCommunityProfile } from "@/lib/types";
import en from "@/messages/en.json";

const ME: MyCommunityProfile = {
  nickname: "ann", bio: null, is_public: false, show_performance: false, show_rank: false,
  watchlists: [{ id: "w1", name: "Tech", is_public: false }], suggested_nickname: null,
};
const POST: CommunityPost = {
  id: 7, parent_id: null, symbol: "AAPL", body: "<b>Strong</b> https://evil.example", created_at: new Date().toISOString(),
  author: { nickname: "bob", is_public: true }, mine: false, comments: 1,
};
const PROFILE: CommunityProfile = {
  nickname: "bob", bio: "Hi", joined: "2026-12-25", followers: 1, following: 0, is_me: false, is_public: true,
  followed_by_me: false, performance: null, rank: null, watchlists: [{ name: "Open", symbols: ["KO"] }],
};

type Call = { path: string; method: string; body: unknown };

/** Routes: "METHOD path" -> body, or [status, body]. */
function mockApi(routes: Record<string, unknown>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const path = String(url).replace("/api/bff/", "").split("?")[0]!;
      const method = init.method ?? "GET";
      calls.push({ path, method, body: init.body ? JSON.parse(String(init.body)) : null });
      const hit = routes[`${method} ${path}`];
      if (hit === undefined) return new Response(JSON.stringify({ detail: "no route" }), { status: 500 });
      const [status, body] = Array.isArray(hit) ? hit : [200, hit];
      return new Response(status === 204 ? null : JSON.stringify(body), { status });
    }),
  );
  return calls;
}

function show(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
        {ui}
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

const page = (...items: CommunityPost[]) => ({ items, next_cursor: null });
const LIST = "community/stocks/AAPL/posts";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("StockDiscussion", () => {
  it("asks for a nickname before the first post", async () => {
    mockApi({ "GET community/me": { ...ME, nickname: null }, [`GET ${LIST}`]: page() });
    show(<StockDiscussion symbol="AAPL" />);
    expect((await screen.findByRole("link", { name: "Set up your profile" })).getAttribute("href")).toBe("/community/profile");
    expect(screen.queryByLabelText("Your post about AAPL")).toBeNull();
    expect(await screen.findByText(/No posts about AAPL yet/)).toBeTruthy();
  });

  it("shows a post as plain text: no markup, no links", async () => {
    mockApi({ "GET community/me": ME, [`GET ${LIST}`]: page(POST) });
    show(<StockDiscussion symbol="AAPL" />);
    const body = await screen.findByText("<b>Strong</b> https://evil.example");
    expect(body.querySelector("a, b")).toBeNull();
    expect(screen.getByRole("link", { name: "bob" }).getAttribute("href")).toBe("/u/bob");
  });

  it("doesn't link to a private author", async () => {
    mockApi({ "GET community/me": ME, [`GET ${LIST}`]: page({ ...POST, author: { nickname: "bob", is_public: false } }) });
    show(<StockDiscussion symbol="AAPL" />);
    await screen.findByText("bob");
    expect(screen.queryByRole("link", { name: "bob" })).toBeNull();
  });

  it("sends a post and reloads the list; keeps the text when it fails", async () => {
    const routes: Record<string, unknown> = {
      "GET community/me": ME, [`GET ${LIST}`]: page(), [`POST ${LIST}`]: [429, { code: "post_rate_limited" }],
    };
    const calls = mockApi(routes);
    show(<StockDiscussion symbol="AAPL" />);
    const box = (await screen.findByLabelText("Your post about AAPL")) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: "  Hello " } });
    fireEvent.click(screen.getByRole("button", { name: "Post" }));
    await screen.findByText(/posting too fast/);
    expect(box.value).toBe("  Hello ");
    routes[`POST ${LIST}`] = [201, POST];
    routes[`GET ${LIST}`] = page({ ...POST, body: "Hello", mine: true });
    fireEvent.click(screen.getByRole("button", { name: "Post" }));
    await screen.findByText("Hello");
    expect(box.value).toBe("");
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([{ body: "Hello" }, { body: "Hello" }]);
  });

  it("opens comments, reports a post, and deletes only your own", async () => {
    const mine = { ...POST, id: 8, body: "mine", mine: true };
    const calls = mockApi({
      "GET community/me": ME, [`GET ${LIST}`]: page(mine, POST),
      "GET community/posts/7/comments": page({ ...POST, id: 9, parent_id: 7, body: "a comment", comments: 0 }),
      "POST community/posts/7/report": [204, null], "DELETE community/posts/8": [204, null],
    });
    show(<StockDiscussion symbol="AAPL" />);
    const [first, second] = await waitFor(() => {
      const items = within(screen.getByTestId("posts")).getAllByRole("article");
      expect(items).toHaveLength(2);
      return items as [HTMLElement, HTMLElement];
    });
    expect(within(first).queryByRole("button", { name: "Report" })).toBeNull();
    fireEvent.click(within(first).getByRole("button", { name: "Delete" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false); // asks first
    fireEvent.click(within(first).getAllByRole("button", { name: "Delete" })[1]!);
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));

    fireEvent.click(within(second).getByRole("button", { name: "Report" }));
    fireEvent.change(within(second).getByLabelText("What’s wrong with it?"), { target: { value: "scam" } });
    fireEvent.click(within(second).getByRole("button", { name: "Send report" }));
    await within(second).findByText("Reported, thank you");
    expect(calls.find((c) => c.path.endsWith("/report"))?.body).toEqual({ reason: "scam" });

    fireEvent.click(screen.getAllByRole("button", { name: "1 comment" })[1]!);
    expect(await screen.findByText("a comment")).toBeTruthy();
  });
});

describe("CommunityProfileView", () => {
  it("starts private and sends exactly what was switched on", async () => {
    const calls = mockApi({
      "GET community/me": { ...ME, nickname: null, suggested_nickname: "ann_lb" }, "GET users/me": { paper_trading: true },
      "PUT community/me": { ...ME, nickname: "ann_lb", is_public: true },
    });
    show(<CommunityProfileView />);
    expect(((await screen.findByLabelText("Nickname")) as HTMLInputElement).value).toBe("ann_lb");
    const boxes = await waitFor(() => {
      const all = screen.getAllByRole("checkbox") as HTMLInputElement[];
      expect(all).toHaveLength(4);
      return all as [HTMLInputElement, HTMLInputElement, HTMLInputElement, HTMLInputElement];
    });
    expect(boxes.map((b) => b.checked)).toEqual([false, false, false, false]);
    fireEvent.click(boxes[0]); // public
    fireEvent.click(boxes[1]); // return
    fireEvent.click(screen.getByLabelText("Tech"));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect((await screen.findByRole("link", { name: "View profile" })).getAttribute("href")).toBe("/u/ann_lb");
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      nickname: "ann_lb", bio: null, is_public: true, show_performance: true, show_rank: false, public_watchlist_ids: ["w1"],
    });
  });

  it("rejects a bad nickname without a request", async () => {
    const calls = mockApi({ "GET community/me": ME, "GET users/me": { paper_trading: false } });
    show(<CommunityProfileView />);
    fireEvent.change(await screen.findByLabelText("Nickname"), { target: { value: "no spaces" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });
});

describe("UserView", () => {
  it("shows only what is shared, and follows", async () => {
    const calls = mockApi({
      "GET community/users/bob": PROFILE, "GET community/users/bob/posts": page(),
      "PUT community/users/bob/follow": { followed_by_me: true, followers: 2 },
    });
    show(<UserView nickname="bob" />);
    await screen.findByRole("heading", { name: "bob" });
    expect(screen.queryByText("Leaderboard rank")).toBeNull();
    expect(screen.queryByText(/Paper trading return/)).toBeNull();
    expect(screen.getByRole("link", { name: "KO" }).getAttribute("href")).toBe("/stocks/KO");
    fireEvent.click(screen.getByRole("button", { name: "Follow" }));
    await screen.findByRole("button", { name: "Unfollow" });
    expect(screen.getByText(/2 followers/)).toBeTruthy();
    expect(calls.some((c) => c.method === "PUT")).toBe(true);
  });

  it("says a private profile isn't there", async () => {
    mockApi({ "GET community/users/bob": [404, { code: "profile_not_found" }] });
    show(<UserView nickname="bob" />);
    expect(await screen.findByText("Profile not found")).toBeTruthy();
  });
});

describe("ReportsView (admin)", () => {
  it("lists reported posts; removing asks first, keeping doesn't", async () => {
    const post = { id: 7, parent_id: null, symbol: "AAPL", body: "10x guaranteed", created_at: POST.created_at, nickname: "bob",
      author_email: "bob@example.com", reports: 3, reasons: { scam: 2, spam: 1 } };
    const routes: Record<string, unknown> = {
      "GET admin/reports": { items: [post] }, "POST admin/reports/7/remove": [204, null], "GET users/me": { timezone: "UTC" },
    };
    const calls = mockApi(routes);
    show(<ReportsView />);
    expect(await screen.findByText(/3 reports: Scam or stock promotion \(2\), Spam \(1\)/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove post" }));
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    routes["GET admin/reports"] = { items: [] };
    fireEvent.click(screen.getByRole("button", { name: "Yes, remove" }));
    expect(await screen.findByText("No open reports.")).toBeTruthy();
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual(["admin/reports/7/remove"]);
  });
});

describe("routes", () => {
  it("lets only the community routes through the BFF", () => {
    const ok = (m: string, p: string) => allowedBackendPath(m, p.split("/")) !== null;
    for (const [m, p] of [["GET", "community/feed"], ["PUT", "community/users/_ann-1/follow"], ["POST", "community/stocks/BRK.B/posts"],
      ["DELETE", "community/posts/12"], ["POST", "admin/reports/12/remove"]] as const) expect(ok(m, p), p).toBe(true);
    for (const [m, p] of [["DELETE", "community/me"], ["POST", "community/posts/x/report"], ["GET", "community/users/ab"],
      ["POST", "admin/reports/12/ban"], ["PATCH", "community/posts/12"]] as const) expect(ok(m, p), p).toBe(false);
  });

  it("needs a login", () => {
    for (const p of ["/community", "/community/profile", "/u/ann"]) expect(isProtected(p)).toBe(true);
    expect(isProtected("/unknown")).toBe(false);
  });
});
