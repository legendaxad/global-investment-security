"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bot, Loader2, MessageSquarePlus, SendHorizontal, ShieldAlert, Sparkles, UserRound } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { AssistantMarkdown } from "@/components/assistant-markdown";
import { Button, Card, ErrorBox, LoadingRows, Notice, PageTitle, cx } from "@/components/ui";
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

  return (
    <div className="space-y-4">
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
        <span className="inline-flex items-center gap-2">
          <Sparkles className="size-6 text-brand-600" aria-hidden />
          {t("title")}
        </span>
      </PageTitle>
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("subtitle")}</p>

      <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
        <ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
        <p>{t("disclaimer")}</p>
      </div>

      {status.isPending && <LoadingRows rows={2} />}
      {status.isError && <ErrorBox error={status.error} onRetry={() => void status.refetch()} />}
      {s && !s.enabled && <Notice>{t("notConfigured")}</Notice>}

      {s?.enabled && (
        <Card className="flex flex-col gap-4 p-0 sm:p-0">
          <div aria-live="polite" aria-busy={send.isPending} className="flex max-h-[60vh] min-h-64 flex-col gap-4 overflow-y-auto p-4 sm:p-5">
            {messages.length === 0 && !send.isPending ? (
              <Suggestions onPick={(text) => ask(text)} disabled={outOfQuestions} />
            ) : (
              messages.map((m, i) => <Bubble key={i} message={m} />)
            )}
            {send.isPending && (
              <div role="status" className="flex items-center gap-2 text-sm text-slate-500 dark:text-slate-400">
                <Loader2 className="size-4 animate-spin" aria-hidden />
                {t("thinking")}
              </div>
            )}
            <div ref={endRef} />
          </div>

          <form onSubmit={onSubmit} className="border-t border-slate-200 p-3 sm:p-4 dark:border-slate-800">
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
                className="min-h-11 flex-1 resize-y rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-500/30 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
              <Button type="submit" disabled={!canSend} loading={send.isPending} aria-label={t("send")}>
                <SendHorizontal className="size-4" aria-hidden />
                <span className="hidden sm:inline">{t("send")}</span>
              </Button>
            </div>
            <div className="mt-2 flex flex-wrap justify-between gap-2 text-xs text-slate-500 dark:text-slate-400">
              <span>{t("privacy")}</span>
              {s && <span>{t("remaining", { count: s.remaining_today })}</span>}
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}

function Suggestions({ onPick, disabled }: { onPick: (text: string) => void; disabled: boolean }) {
  const t = useTranslations("assistant");
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-4 py-4 text-center">
      <Bot className="size-10 text-brand-600" aria-hidden />
      <p className="font-medium text-slate-700 dark:text-slate-200">{t("suggestionsTitle")}</p>
      <ul className="flex max-w-2xl flex-wrap justify-center gap-2">
        {SUGGESTIONS.map((key) => (
          <li key={key}>
            <button
              type="button"
              disabled={disabled}
              onClick={() => onPick(t(`suggestions.${key}`))}
              className="rounded-full border border-slate-300 px-3 py-1.5 text-sm text-slate-700 hover:border-brand-500 hover:bg-brand-50 disabled:opacity-60 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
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
    <div className={cx("flex gap-2", mine && "flex-row-reverse")}>
      <span
        aria-hidden
        className={cx(
          "mt-0.5 inline-flex size-7 shrink-0 items-center justify-center rounded-full",
          mine ? "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-100" : "bg-brand-50 text-brand-700 dark:bg-slate-800 dark:text-brand-100",
        )}
      >
        {mine ? <UserRound className="size-4" /> : <Bot className="size-4" />}
      </span>
      <div
        className={cx(
          "max-w-[85%] rounded-2xl px-3.5 py-2.5",
          mine
            ? "whitespace-pre-wrap bg-brand-600 text-sm text-white"
            : "border border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-100",
        )}
      >
        <span className="sr-only">{mine ? t("you") : t("assistantName")}: </span>
        {mine ? message.content : <AssistantMarkdown text={message.content} />}
        {!mine && message.stopped === "too_long" && <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">{t("cutShort")}</p>}
        {!mine && tools.length > 0 && (
          <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
            {t("checked", { value: tools.map((name) => t(`tools.${name}` as never)).join(", ") })}
          </p>
        )}
      </div>
    </div>
  );
}
