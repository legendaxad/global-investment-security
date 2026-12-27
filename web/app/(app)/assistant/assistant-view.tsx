"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, MessageSquarePlus, SendHorizontal, ShieldAlert, UserRound } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { AssistantMarkdown } from "@/components/assistant-markdown";
import { Button, Card, ErrorBox, LoadingRows, Notice, PageTitle, cx, inputClass } from "@/components/ui";
import { api } from "@/lib/api";
import type { AssistantReply, AssistantStatus, ChatTurn } from "@/lib/types";

export const assistantStatusKey = ["assistant", "status"] as const;
/** The chat lives in this browser tab only: the server stores nothing. */
export const STORAGE_KEY = "gis.assistant.chat";
const MAX_STORED = 40;
const SUGGESTIONS = ["trend", "risks", "portfolio", "earnings", "dividend", "predict"] as const;
const KNOWN_TOOLS = new Set([
  "search_stocks", "get_quote", "get_company_overview", "get_price_trend", "get_company_news", "get_market_news",
  "get_dividends", "get_symbol_earnings", "get_my_portfolio", "get_my_watchlists", "get_my_upcoming_earnings",
]);

export interface ChatMessage extends ChatTurn {
  tools?: string[];
  stopped?: AssistantReply["stopped"];
}

export function loadChat(): ChatMessage[] {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY);
    const parsed: unknown = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (m): m is ChatMessage =>
        typeof m === "object" && m !== null && (m.role === "user" || m.role === "assistant") && typeof m.content === "string",
    );
  } catch {
    return [];
  }
}

function saveChat(messages: ChatMessage[]) {
  try {
    if (messages.length) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(messages.slice(-MAX_STORED)));
    else sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    /* storage full or blocked: the chat still works, it just isn't kept */
  }
}

/** The turns sent back with a question: text only, nothing the page added. */
export function historyFor(messages: ChatMessage[]): ChatTurn[] {
  return messages.map(({ role, content }) => ({ role, content }));
}

export function AssistantView() {
  const t = useTranslations("assistant");
  const queryClient = useQueryClient();
  const status = useQuery({
    queryKey: assistantStatusKey,
    queryFn: () => api<AssistantStatus>("assistant/status"),
    staleTime: 60_000,
  });
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [loaded, setLoaded] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Restore this tab's chat, and take a question from ?ask= (the stock page's "Ask AI" link).
  useEffect(() => {
    /* eslint-disable react-hooks/set-state-in-effect -- sessionStorage and the URL exist only in the browser */
    setMessages(loadChat());
    const ask = new URLSearchParams(window.location.search).get("ask");
    if (ask) setInput(ask.slice(0, 500));
    setLoaded(true);
    /* eslint-enable react-hooks/set-state-in-effect */
  }, []);

  useEffect(() => {
    if (loaded) saveChat(messages);
  }, [messages, loaded]);

  const send = useMutation({
    mutationFn: (vars: { message: string; history: ChatTurn[] }) =>
      api<AssistantReply>("assistant/chat", { method: "POST", body: vars }),
    onSuccess: (data) => {
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: data.reply, tools: data.tools_used, stopped: data.stopped },
      ]);
      queryClient.setQueryData<AssistantStatus>(assistantStatusKey, (old) =>
        old ? { ...old, remaining_today: data.remaining_today } : old,
      );
    },
    onError: (_error, vars) => {
      // Take the question back off the chat and put it in the box again, so nothing is lost.
      setMessages((prev) => (prev.at(-1)?.role === "user" ? prev.slice(0, -1) : prev));
      setInput(vars.message);
    },
  });

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [messages.length, send.isPending]);

  const s = status.data;
  const maxChars = s?.max_message_chars ?? 2000;
  const outOfQuestions = s !== undefined && s.remaining_today <= 0;
  const canSend = Boolean(s?.enabled) && !outOfQuestions && !send.isPending && input.trim().length > 0 && input.length <= maxChars;

  function ask(text: string) {
    const message = text.trim();
    if (!message || send.isPending || !s?.enabled || outOfQuestions) return;
    const history = historyFor(messages);
    setMessages([...messages, { role: "user", content: message }]);
    setInput("");
    send.reset();
    send.mutate({ message, history });
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (canSend) ask(input);
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (canSend) ask(input);
    }
  }

  function newChat() {
    setMessages([]);
    send.reset();
    inputRef.current?.focus();
  }

  const state = send.isPending ? "working" : s?.enabled && !outOfQuestions ? "ready" : "offline";

  return (
    <>
      <PageTitle
        action={
          messages.length > 0 && (
            <Button variant="secondary" size="sm" onClick={newChat} disabled={send.isPending}>
              <MessageSquarePlus className="size-4" aria-hidden />
              {t("newChat")}
            </Button>
          )
        }
      >
        {t("title")}
      </PageTitle>
      <p className="-mt-3 mb-5 max-w-3xl text-sm text-slate-600 dark:text-slate-400">{t("subtitle")}</p>

      {status.isPending && <LoadingRows rows={2} />}
      {status.isError && <ErrorBox error={status.error} onRetry={() => void status.refetch()} />}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_19rem]">
        <div className="min-w-0 space-y-4">
          {s && !s.enabled && <Notice>{t("notConfigured")}</Notice>}
          {s?.enabled && (
            <Card aria-label={t("title")} className="flex flex-col p-0!">
              <div className="flex items-center gap-3 border-b border-(--panel-line) px-4 py-3 sm:px-5">
                <StatusLight state={state} />
                <span className="text-sm font-medium">{t(state)}</span>
                <span className="ml-auto text-xs text-slate-600 dark:text-slate-400">{t("remaining", { count: s.remaining_today })}</span>
              </div>
              <div aria-live="polite" aria-busy={send.isPending} className="flex h-[min(58dvh,40rem)] min-h-72 flex-col gap-5 overflow-y-auto overscroll-contain p-4 sm:p-5">
                {messages.length === 0 && !send.isPending ? (
                  <Suggestions onPick={(text) => ask(text)} disabled={outOfQuestions} />
                ) : (
                  messages.map((m, i) => <Bubble key={i} message={m} />)
                )}
                {send.isPending && (
                  <div role="status" className="arrive flex items-center gap-3 text-sm text-slate-600 dark:text-slate-400">
                    <Avatar />
                    <span aria-hidden className="flex h-5 items-center gap-1">
                      {[0, 1, 2, 3].map((i) => (
                        <span key={i} className="think-bar" style={{ animationDelay: `${i * 130}ms` }} />
                      ))}
                    </span>
                    {t("thinking")}
                  </div>
                )}
                <div ref={endRef} />
              </div>

              <form onSubmit={onSubmit} className="border-t border-(--panel-line) p-3 sm:p-4">
                {send.isError && (
                  <div className="mb-3">
                    <ErrorBox error={send.error} />
                  </div>
                )}
                {outOfQuestions && (
                  <div className="mb-3">
                    <Notice>{t("limitReached")}</Notice>
                  </div>
                )}
                <label htmlFor="assistant-input" className="sr-only">
                  {t("inputLabel")}
                </label>
                <div className="flex items-end gap-2">
                  <textarea
                    id="assistant-input"
                    ref={inputRef}
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={onKeyDown}
                    rows={2}
                    maxLength={maxChars}
                    placeholder={t("placeholder")}
                    disabled={outOfQuestions}
                    className={cx(inputClass, "min-w-0 flex-1 resize-y disabled:opacity-60")}
                  />
                  <Button type="submit" disabled={!canSend} loading={send.isPending} aria-label={t("send")}>
                    <SendHorizontal className="size-4" aria-hidden />
                    <span className="hidden sm:inline">{t("send")}</span>
                  </Button>
                </div>
              </form>
            </Card>
          )}
        </div>
        <aside className="space-y-4 text-sm">
          <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3.5 py-3 text-amber-900 dark:text-amber-200">
            <ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
            <p>{t("disclaimer")}</p>
          </div>
          {s?.enabled && (
            <Card aria-labelledby="assistant-tools" className="hidden lg:block">
              <h2 id="assistant-tools" className="mb-3 font-semibold">
                {t("canCheck")}
              </h2>
              <ul className="flex flex-wrap gap-1.5">
                {[...KNOWN_TOOLS].map((name) => (
                  <li key={name} className="chip px-2 py-1 text-xs text-slate-700 dark:text-slate-300">
                    {t(`tools.${name}` as never)}
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <p className="px-1 text-xs text-slate-600 dark:text-slate-400">{t("privacy")}</p>
        </aside>
      </div>
    </>
  );
}

/** Shows whether the assistant can take a question; the words next to it say the same. */
function StatusLight({ state }: { state: "ready" | "working" | "offline" }) {
  const tone = { ready: "text-up-dark", working: "text-ion", offline: "text-amber-500" }[state];
  return (
    <span aria-hidden className={cx("relative flex size-5 items-center justify-center", tone)}>
      {state === "working" && <span className="absolute inset-0 animate-spin rounded-full border-2 border-current border-t-transparent opacity-80" />}
      <span className="size-2 rounded-full bg-current shadow-[0_0_10px_currentColor]" />
    </span>
  );
}

function Avatar({ mine }: { mine?: boolean }) {
  return (
    <span
      aria-hidden
      className={cx(
        "btn inline-flex size-8 shrink-0 items-center justify-center border",
        mine ? "border-slate-500/40 bg-slate-500/12 text-slate-700 dark:text-slate-200" : "border-brand-500/45 bg-brand-500/12 text-brand-700 dark:text-brand-100",
      )}
    >
      {mine ? <UserRound className="size-4" /> : <Bot className="size-4" />}
    </span>
  );
}

function Suggestions({ onPick, disabled }: { onPick: (text: string) => void; disabled: boolean }) {
  const t = useTranslations("assistant");
  return (
    <div className="my-auto w-full max-w-3xl self-center py-2">
      <p className="mb-4 font-display text-2xl font-semibold text-slate-900 dark:text-white">{t("suggestionsTitle")}</p>
      <ul className="stagger grid gap-2.5 sm:grid-cols-2">
        {SUGGESTIONS.map((key) => (
          <li key={key}>
            <button
              type="button"
              disabled={disabled}
              onClick={() => onPick(t(`suggestions.${key}`))}
              className="chip h-full min-h-12 w-full px-3.5 py-2.5 text-left text-sm disabled:opacity-60"
            >
              {t(`suggestions.${key}`)}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Bubble({ message }: { message: ChatMessage }) {
  const t = useTranslations("assistant");
  const mine = message.role === "user";
  const tools = [...new Set(message.tools ?? [])].filter((name) => KNOWN_TOOLS.has(name));
  return (
    <div className={cx("arrive flex gap-2.5", mine && "flex-row-reverse")}>
      <Avatar mine={mine} />
      <div
        className={cx(
          "max-w-[85%] min-w-0 px-4 py-3",
          mine ? "btn whitespace-pre-wrap bg-brand-600 text-sm text-white [overflow-wrap:anywhere]" : "cell text-slate-800 dark:text-slate-100",
        )}
      >
        <span className="sr-only">{mine ? t("you") : t("assistantName")}: </span>
        {mine ? message.content : <AssistantMarkdown text={message.content} />}
        {!mine && message.stopped === "too_long" && <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">{t("cutShort")}</p>}
        {!mine && tools.length > 0 && (
          <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
            {t("checked", { value: tools.map((name) => t(`tools.${name}` as never)).join(", ") })}
          </p>
        )}
      </div>
    </div>
  );
}
