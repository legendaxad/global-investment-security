"use client";

import { useQuery } from "@tanstack/react-query";
import { Pause, Play } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { Price, PriceChange } from "@/components/market";
import { Skeleton } from "@/components/ui";
import { api, seg } from "@/lib/api";
import type { Heatmap, HeatmapItem } from "@/lib/types";

/** The day's biggest moves as a slow tape. It stops on hover, on keyboard focus and with its pause button. */
export function MoversTicker() {
  const t = useTranslations("dashboard");
  const tf = useTranslations("fx");
  const [paused, setPaused] = useState(false);
  // Same key as the heatmap, so this adds no request.
  const q = useQuery({ queryKey: ["market", "heatmap"], queryFn: () => api<Heatmap>("market/heatmap"), refetchInterval: 60_000 });
  if (q.isPending) return <Skeleton className="h-12 w-full" />;
  // The heatmap card below shows the error and its retry.
  const items = q.data ? [...q.data.gainers, ...q.data.losers] : [];
  if (items.length === 0) return null;
  const Icon = paused ? Play : Pause;
  return (
    <section aria-label={t("movers")} className="cell flex h-12 items-center overflow-hidden">
      <div className="ticker-window min-w-0 flex-1" data-paused={paused || undefined}>
        <div className="ticker-tape">
          <Tape items={items} />
          <Tape items={items} copy />
        </div>
      </div>
      <button
        type="button"
        onClick={() => setPaused((v) => !v)}
        aria-label={tf(paused ? "play" : "pause")}
        className="inline-flex size-12 shrink-0 items-center justify-center border-l border-(--panel-line) text-slate-600 transition-colors hover:text-slate-900 motion-reduce:hidden dark:text-slate-400 dark:hover:text-white"
      >
        <Icon className="size-4" aria-hidden />
      </button>
    </section>
  );
}

/** The second copy only fills the loop, so it is hidden from assistive tech and the keyboard. */
function Tape({ items, copy }: { items: HeatmapItem[]; copy?: boolean }) {
  return (
    <ul aria-hidden={copy} className={copy ? "flex shrink-0 motion-reduce:hidden" : "flex shrink-0"}>
      {items.map((i) => (
        <li key={i.symbol}>
          <Link
            href={`/stocks/${seg(i.symbol)}`}
            tabIndex={copy ? -1 : undefined}
            className="flex h-12 items-center gap-2.5 px-5 text-sm whitespace-nowrap transition-colors hover:bg-brand-500/10"
          >
            <span className="font-semibold">{i.symbol}</span>
            <Price value={i.quote?.price} className="text-slate-600 dark:text-slate-400" />
            <PriceChange pct={i.quote?.change_pct} showAbsolute={false} className="text-xs" />
          </Link>
        </li>
      ))}
    </ul>
  );
}
