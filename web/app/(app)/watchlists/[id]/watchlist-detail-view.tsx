"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowLeft, ArrowUp, List, X } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { DelayedBadge, Disclaimer } from "@/components/market";
import { QuoteList } from "@/components/quote-table";
import { Button, Card, EmptyState, ErrorBox, LoadingRows, PageTitle } from "@/components/ui";
import { api, seg } from "@/lib/api";
import type { WatchlistDetail } from "@/lib/types";

export function WatchlistDetailView({ id }: { id: string }) {
  const t = useTranslations("watchlists");
  const tc = useTranslations("common");
  const queryClient = useQueryClient();
  const key = ["watchlist", id];
  const [announce, setAnnounce] = useState("");
  const q = useQuery({ queryKey: key, queryFn: () => api<WatchlistDetail>(`watchlists/${seg(id)}`), refetchInterval: 60_000 });

  const remove = useMutation({
    mutationFn: (symbol: string) => api(`watchlists/${seg(id)}/items/${seg(symbol)}`, { method: "DELETE" }),
    onSuccess: (_, symbol) => {
      setAnnounce(t("removed", { symbol }));
      void queryClient.invalidateQueries({ queryKey: key });
      void queryClient.invalidateQueries({ queryKey: ["watchlists"] });
    },
  });

  const reorder = useMutation({
    mutationFn: (symbols: string[]) => api(`watchlists/${seg(id)}/items/order`, { method: "PUT", body: { symbols } }),
    // Optimistic: move the row at once, roll back if the server refuses.
    onMutate: async (symbols) => {
      await queryClient.cancelQueries({ queryKey: key });
      const previous = queryClient.getQueryData<WatchlistDetail>(key);
      if (previous) {
        const bySymbol = new Map(previous.items.map((i) => [i.symbol, i]));
        queryClient.setQueryData<WatchlistDetail>(key, { ...previous, items: symbols.map((s) => bySymbol.get(s)!).filter(Boolean) });
      }
      return { previous };
    },
    onError: (_e, _v, ctx) => ctx?.previous && queryClient.setQueryData(key, ctx.previous),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: key }),
  });

  function move(index: number, delta: -1 | 1) {
    const items = q.data?.items.map((i) => i.symbol) ?? [];
    const target = index + delta;
    if (target < 0 || target >= items.length) return;
    [items[index], items[target]] = [items[target]!, items[index]!];
    reorder.mutate(items);
  }

  return (
    <>
      <Link href="/watchlists" className="mb-3 inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white">
        <ArrowLeft className="size-4" aria-hidden />
        {tc("backTo", { page: t("title") })}
      </Link>
      <PageTitle action={<DelayedBadge />}>{q.data?.name ?? t("title")}</PageTitle>
      <Card>
        <p className="sr-only" aria-live="polite">
          {announce}
        </p>
        {q.isPending ? (
          <LoadingRows rows={5} />
        ) : q.isError ? (
          <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
        ) : q.data.items.length === 0 ? (
          <EmptyState icon={<List className="size-6" />} title={t("detailEmpty")}>
            <Link href="/search" className="text-brand-700 underline dark:text-brand-100">
              {t("findStocks")}
            </Link>
          </EmptyState>
        ) : (
          <>
            {(remove.isError || reorder.isError) && <ErrorBox error={remove.error ?? reorder.error} />}
            <QuoteList
              caption={q.data.name}
              rows={q.data.items.map((item, index, all) => ({
                symbol: item.symbol,
                name: item.name,
                quote: item.quote,
                actions: (
                  <>
                    <Button size="sm" variant="ghost" className="px-2" aria-label={tc("moveUp", { symbol: item.symbol })} disabled={index === 0 || reorder.isPending} onClick={() => move(index, -1)}>
                      <ArrowUp className="size-4" aria-hidden />
                    </Button>
                    <Button size="sm" variant="ghost" className="px-2" aria-label={tc("moveDown", { symbol: item.symbol })} disabled={index === all.length - 1 || reorder.isPending} onClick={() => move(index, 1)}>
                      <ArrowDown className="size-4" aria-hidden />
                    </Button>
                    <Button size="sm" variant="ghost" className="px-2" aria-label={t("removeSymbol", { symbol: item.symbol })} loading={remove.isPending && remove.variables === item.symbol} onClick={() => remove.mutate(item.symbol)}>
                      <X className="size-4 text-red-600 dark:text-red-400" aria-hidden />
                    </Button>
                  </>
                ),
              }))}
            />
            <Disclaimer className="mt-3" />
          </>
        )}
      </Card>
    </>
  );
}
