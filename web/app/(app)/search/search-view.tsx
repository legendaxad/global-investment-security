"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronRight, Search } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";

import { Card, EmptyState, ErrorBox, LoadingRows, PageTitle } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { useDebounced } from "@/lib/hooks";
import type { SymbolMatch } from "@/lib/types";

export function SearchView() {
  const t = useTranslations("search");
  const id = useId();
  const [text, setText] = useState("");
  const query = useDebounced(text.trim(), 300);
  const q = useQuery({
    queryKey: ["search", query],
    queryFn: () => api<{ results: SymbolMatch[] }>("stocks/search", { query: { q: query, limit: 20 } }),
    enabled: query.length >= 1,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60_000,
  });
  const results = query ? (q.data?.results ?? []) : [];

  return (
    <>
      <PageTitle>{t("title")}</PageTitle>
      <Card>
        <label htmlFor={id} className="block text-sm font-medium text-slate-800 dark:text-slate-200">
          {t("label")}
        </label>
        <div className="relative mt-1.5">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-5 -translate-y-1/2 text-slate-400" aria-hidden />
          <input
            id={id}
            type="search"
            aria-describedby={`${id}-hint`}
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder={t("placeholder")}
            autoComplete="off"
            autoCapitalize="characters"
            spellCheck={false}
            maxLength={64}
            autoFocus
            className="block min-h-12 w-full rounded-lg border border-slate-300 bg-white py-2 pl-10 pr-3 text-base dark:border-slate-700 dark:bg-slate-900"
          />
        </div>
        <p id={`${id}-hint`} className="mt-1.5 text-xs text-slate-500 dark:text-slate-400">
          {t("hint")}
        </p>

        <div className="mt-4" aria-live="polite" aria-busy={q.isFetching}>
          {query && q.isPending ? (
            <LoadingRows rows={4} label={t("searching")} />
          ) : q.isError ? (
            <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
          ) : query && results.length === 0 ? (
            <EmptyState title={t("noResults", { query })} />
          ) : results.length > 0 ? (
            <>
              <p className="sr-only">{t("results", { count: results.length })}</p>
              <ul id={`${id}-results`} className="divide-y divide-slate-200 dark:divide-slate-800">
                {results.map((r) => (
                  <li key={r.symbol}>
                    <Link
                      href={`/stocks/${seg(r.symbol)}`}
                      className="flex min-h-12 items-center gap-3 rounded-md px-2 py-2 hover:bg-slate-50 dark:hover:bg-slate-800/60"
                    >
                      <span className="w-20 shrink-0 font-semibold text-slate-900 dark:text-white">{r.symbol}</span>
                      <span className="min-w-0 flex-1 truncate text-sm text-slate-700 dark:text-slate-300">{r.name}</span>
                      <span className="hidden text-xs text-slate-500 sm:inline">{r.exchange}</span>
                      <ChevronRight className="size-4 text-slate-400" aria-hidden />
                    </Link>
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </div>
      </Card>
    </>
  );
}
