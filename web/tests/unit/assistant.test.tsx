// @vitest-environment jsdom
/** AI market assistant: the chat page, the safe Markdown renderer, the BFF allowlist and timeout. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AssistantView, STORAGE_KEY, historyFor, loadChat } from "@/app/(app)/assistant/assistant-view";
import { AssistantMarkdown, parseBlocks } from "@/components/assistant-markdown";
import { gate, isProtected } from "@/lib/auth-gate";
import { ApiError } from "@/lib/api";
import { errorKey } from "@/lib/errors";
import { allowedBackendPath } from "@/lib/server/allowlist";
import { timeoutFor } from "@/lib/server/backend";
import type { AssistantReply, AssistantStatus } from "@/lib/types";
import en from "@/messages/en.json";

const STATUS: AssistantStatus = {
  enabled: true, daily_limit: 50, remaining_today: 7, max_message_chars: 2000,
  disclaimer: "AI-generated analysis from delayed data. It can be wrong. Educational information, not financial advice.",
};
const REPLY: AssistantReply = {
  reply: "**AAPL** is up 12% this year.\n\n- RSI: 61\n- Above its 200-day average",
  tools_used: ["get_price_trend", "get_price_trend", "get_quote", "not_a_tool"],
  remaining_today: 6, stopped: "done", disclaimer: STATUS.disclaimer,
};

type Call = { url: string; method: string; body: unknown };

function mockApi(chat: () => Response, status: AssistantStatus = STATUS): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      calls.push({ url: String(url), method: init.method ?? "GET", body: init.body ? JSON.parse(String(init.body)) : null });
      if (String(url).endsWith("/assistant/status")) return json(200, status);
      return chat();
    }),
  );
  return calls;
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

function renderView() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
        <AssistantView />
      </NextIntlClientProvider>
    </QueryClientProvider>,
  );
}

const box = () => screen.getByLabelText("Your question") as HTMLTextAreaElement;

beforeEach(() => sessionStorage.clear());
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

describe("AssistantView", () => {
  it("sends a question with the earlier turns and shows the answer", async () => {
    const calls = mockApi(() => json(200, REPLY));
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify([
      { role: "user", content: "Hi" },
      { role: "assistant", content: "Hello!", tools: ["get_quote"] },
    ]));
    renderView();
    expect(await screen.findByText("7 questions left today")).toBeTruthy();
    expect(screen.getByText(/does not predict prices/)).toBeTruthy();
    expect(screen.getByText("Hello!")).toBeTruthy();

    fireEvent.change(box(), { target: { value: "  How is AAPL doing?  " } });
    fireEvent.keyDown(box(), { key: "Enter" });

    expect(await screen.findByText("AAPL")).toBeTruthy(); // **AAPL** rendered bold
    expect(screen.getByText("RSI: 61")).toBeTruthy();
    expect(screen.getByText("Checked: price trend, quote")).toBeTruthy(); // deduplicated, unknown names dropped
    expect(screen.getByText("6 questions left today")).toBeTruthy();
    expect(box().value).toBe("");

    const chat = calls.find((c) => c.url === "/api/bff/assistant/chat")!;
    expect(chat.method).toBe("POST");
    expect(chat.body).toEqual({
      message: "How is AAPL doing?",
      history: [{ role: "user", content: "Hi" }, { role: "assistant", content: "Hello!" }],
    });
    await waitFor(() => expect(loadChat()).toHaveLength(4));
  });

  it("starts from a suggestion, and New chat clears the conversation", async () => {
    mockApi(() => json(200, { ...REPLY, reply: "Nobody can reliably predict that.", tools_used: [] }));
    renderView();
    fireEvent.click(await screen.findByRole("button", { name: "Can you predict where TSLA goes next week?" }));
    expect(await screen.findByText("Nobody can reliably predict that.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "New chat" }));
    expect(screen.queryByText("Nobody can reliably predict that.")).toBeNull();
    expect(screen.getByText("Try asking")).toBeTruthy();
    await waitFor(() => expect(sessionStorage.getItem(STORAGE_KEY)).toBeNull());
  });

  it("puts the question back in the box when the request fails", async () => {
    mockApi(() => json(429, { detail: "Daily question limit reached. Try again tomorrow.", code: "assistant_daily_limit" }));
    renderView();
    await screen.findByText("7 questions left today");
    fireEvent.change(box(), { target: { value: "What about MSFT?" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toContain("today’s questions");
    expect(box().value).toBe("What about MSFT?");
    expect(screen.queryByText("What about MSFT?", { selector: "div" })).toBeNull();
  });

  it("says so when the assistant is not configured", async () => {
    mockApi(() => json(503, {}), { ...STATUS, enabled: false });
    renderView();
    expect(await screen.findByText("The AI assistant isn’t set up on this server yet.")).toBeTruthy();
    expect(screen.queryByLabelText("Your question")).toBeNull();
  });

  it("blocks sending when no questions are left today", async () => {
    mockApi(() => json(200, REPLY), { ...STATUS, remaining_today: 0 });
    renderView();
    expect(await screen.findByText("0 questions left today")).toBeTruthy();
    expect(box().disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("takes a question from ?ask=", async () => {
    window.history.replaceState(null, "", "/assistant?ask=Tell%20me%20about%20KO");
    mockApi(() => json(200, REPLY));
    renderView();
    await screen.findByText("7 questions left today");
    expect(box().value).toBe("Tell me about KO");
  });
});

describe("chat storage", () => {
  it("ignores broken or foreign data", () => {
    sessionStorage.setItem(STORAGE_KEY, "{not json");
    expect(loadChat()).toEqual([]);
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify([{ role: "system", content: "x" }, { role: "user", content: "ok" }, 5]));
    expect(loadChat()).toEqual([{ role: "user", content: "ok" }]);
  });

  it("history keeps only role and text", () => {
    expect(historyFor([{ role: "assistant", content: "a", tools: ["get_quote"], stopped: "done" }])).toEqual([
      { role: "assistant", content: "a" },
    ]);
  });
});

describe("AssistantMarkdown", () => {
  it("parses headings, paragraphs and both kinds of list", () => {
    expect(parseBlocks("## Trend\nUp this year,\nmostly.\n\n- one\n- two\n  continued\n1. first\n2. second")).toEqual([
      { kind: "heading", text: "Trend" },
      { kind: "paragraph", text: "Up this year, mostly." },
      { kind: "list", ordered: false, items: ["one", "two continued"] },
      { kind: "list", ordered: true, items: ["first", "second"] },
    ]);
  });

  it("renders markup as plain text, never as HTML", () => {
    const { container } = render(<AssistantMarkdown text={'<img src=x onerror="alert(1)"> **bold** [link](https://evil.example) `code`'} />);
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("a")).toBeNull();
    expect(container.querySelector("strong")?.textContent).toBe("bold");
    expect(container.querySelector("code")?.textContent).toBe("code");
    expect(container.textContent).toContain('<img src=x onerror="alert(1)">');
  });
});

describe("BFF", () => {
  it("the page needs a session", () => {
    expect(isProtected("/assistant")).toBe(true);
    expect(gate({ pathname: "/assistant", search: "?ask=x", hasAccess: false, hasSession: false })).toBe(
      "/login?next=%2Fassistant%3Fask%3Dx",
    );
  });

  it("allows only the assistant's two routes", () => {
    expect(allowedBackendPath("GET", ["assistant", "status"])).toBe("assistant/status");
    expect(allowedBackendPath("POST", ["assistant", "chat"])).toBe("assistant/chat");
    expect(allowedBackendPath("GET", ["assistant", "chat"])).toBeNull();
    expect(allowedBackendPath("POST", ["assistant", "status"])).toBeNull();
  });

  it("gives the chat a longer timeout than other calls", () => {
    expect(timeoutFor("assistant/chat")).toBe(110_000);
    expect(timeoutFor("stocks/AAPL")).toBe(20_000);
  });

  it("maps the assistant's error codes to messages", () => {
    for (const code of ["assistant_disabled", "assistant_daily_limit", "assistant_timeout", "assistant_busy"]) {
      expect(errorKey(new ApiError(503, code, null))).toBe(`errors.${code}`);
    }
  });
});
