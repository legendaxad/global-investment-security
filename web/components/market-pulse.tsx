"use client";

import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Newspaper } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";

import { DelayedBadge, Disclaimer, Price, PriceChange, StaleNote } from "@/components/market";
import { Card, CardTitle, EmptyState, ErrorBox, LoadingRows, Skeleton } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { formatDateTime, formatPercent, formatRelative } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";
import { squarify, type Rect } from "@/lib/treemap";
import type { Heatmap, HeatmapItem, NewsItem, NewsResponse } from "@/lib/types";

/** The heatmap is cached for 3 minutes on the server; polling more often only re-reads that cache. */
const HEATMAP_REFRESH_MS = 60_000;
const NEWS_REFRESH_MS = 5 * 60_000;
/** A move of this many percent or more gets the strongest colour. */
const FULL_COLOUR_PCT = 3;
const SECTOR_HEADER_PX = 18;
const GAP_PX = 2;

/** Tile background: grey when flat or unknown, deeper green / red the bigger the move. */
export function heatColor(pct: number | null | undefined): string {
  if (pct === null || pct === undefined || !Number.isFinite(pct)) return "hsl(215 12% 62%)";
  if (Math.abs(pct) < 0.05) return "hsl(215 14% 42%)";
  const t = Math.min(1, Math.abs(pct) / FULL_COLOUR_PCT);
  const hue = pct > 0 ? 146 : 0;
  return `hsl(${hue} ${Math.round(18 + t * 52)}% ${Math.round(38 - t * 12)}%)`;
}

function useSize<T extends HTMLElement>(): [React.RefObject<T | null>, { w: number; h: number }] {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const update = () => setSize({ w: el.clientWidth, h: el.clientHeight });
    update();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, size];
}

interface LaidOut {
  sectors: { name: string; rect: Rect; showLabel: boolean }[];
  tiles: { item: HeatmapItem; rect: Rect }[];
}

/** Sectors first (sized by their total market cap), then the stocks inside each one. */
export function layoutHeatmap(items: HeatmapItem[], w: number, h: number): LaidOut {
  const sums = new Map<string, number>();
  for (const i of items) sums.set(i.sector, (sums.get(i.sector) ?? 0) + i.market_cap);
  const sectorRects = squarify([...sums.entries()], ([, sum]) => sum, { x: 0, y: 0, w, h });
  const sectors: LaidOut["sectors"] = [];
  const tiles: LaidOut["tiles"] = [];
  for (const s of sectorRects) {
    const name = s.item[0];
    const showLabel = s.h > SECTOR_HEADER_PX * 3 && s.w > 70;
    const inner = showLabel ? { x: s.x, y: s.y + SECTOR_HEADER_PX, w: s.w, h: s.h - SECTOR_HEADER_PX } : s;
    sectors.push({ name, rect: s, showLabel });
    for (const t of squarify(items.filter((i) => i.sector === name), (i) => i.market_cap, inner)) {
      tiles.push({ item: t.item, rect: t });
    }
  }
  return { sectors, tiles };
}

export function MarketHeatmap({ className }: { className?: string }) {
  const t = useTranslations("pulse");
  const tc = useTranslations("common");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const q = useQuery({ queryKey: ["market", "heatmap"], queryFn: () => api<Heatmap>("market/heatmap"), refetchInterval: HEATMAP_REFRESH_MS });
  return (
    <Card aria-labelledby="heatmap-title" className={className}>
      <CardTitle id="heatmap-title" action={<DelayedBadge />}>
        {t("heatmap")}
      </CardTitle>
      <p className="-mt-2 mb-3 text-sm text-slate-600 dark:text-slate-400">{t("heatmapHint")}</p>
      {q.isPending ? (
        <Skeleton className="aspect-[4/3] w-full sm:aspect-[16/9]" />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <>
          <HeatmapTiles items={q.data.items} />
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
            <HeatLegend />
            <p className="text-xs text-slate-600 dark:text-slate-400">{tc("asOf", { time: formatDateTime(q.data.as_of, locale, timeZone) })}</p>
          </div>
          <div className="mt-1 space-y-1">
            <StaleNote stale={q.data.stale} />
            <Disclaimer />
          </div>
        </>
      )}
    </Card>
  );
}

function HeatmapTiles({ items }: { items: HeatmapItem[] }) {
  const t = useTranslations("pulse");
  const tc = useTranslations("common");
  const locale = useLocale();
  const [ref, size] = useSize<HTMLDivElement>();
  const layout = useMemo(() => layoutHeatmap(items, size.w, size.h), [items, size.w, size.h]);
  return (
    <div ref={ref} className="relative aspect-[4/3] w-full overflow-hidden rounded-lg bg-slate-900 sm:aspect-[16/9]" data-testid="heatmap">
      <ul aria-label={t("heatmap")}>
        {layout.sectors.map(({ name, rect, showLabel }) =>
          showLabel ? (
            <li
              key={`s-${name}`}
              aria-hidden
              className="pointer-events-none absolute truncate px-1.5 text-[11px] leading-[18px] font-semibold tracking-wide text-slate-300 uppercase"
              style={{ left: rect.x, top: rect.y, width: rect.w }}
            >
              {name}
            </li>
          ) : null,
        )}
        {layout.tiles.map(({ item, rect }) => {
          const pct = item.quote?.change_pct;
          const big = rect.w > 64 && rect.h > 44;
          const small = rect.w > 34 && rect.h > 22;
          const label = item.quote
            ? t("tileLabel", { name: item.name, symbol: item.symbol, pct: formatPercent(pct, locale) })
            : `${item.name} (${item.symbol}): ${tc("noPrice")}`;
          return (
            <li
              key={item.symbol}
              className="absolute"
              style={{ left: rect.x, top: rect.y, width: Math.max(0, rect.w - GAP_PX), height: Math.max(0, rect.h - GAP_PX) }}
            >
              <Link
                href={`/stocks/${seg(item.symbol)}`}
                title={label}
                aria-label={label}
                data-testid={`tile-${item.symbol}`}
                className="flex size-full flex-col items-center justify-center overflow-hidden rounded-sm text-center text-white transition hover:brightness-110 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-white"
                style={{ backgroundColor: heatColor(pct) }}
              >
                {small && <span className={big ? "text-sm font-bold sm:text-base" : "text-[10px] font-semibold"}>{item.symbol}</span>}
                {big && <span className="tabular text-xs opacity-90">{item.quote ? formatPercent(pct, locale) : "—"}</span>}
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function HeatLegend() {
  const t = useTranslations("pulse");
  const locale = useLocale();
  const stops = [-3, -2, -1, 0, 1, 2, 3];
  return (
    <div className="flex items-center gap-1 text-xs text-slate-600 dark:text-slate-400" aria-label={t("legend")}>
      {stops.map((s) => (
        <span key={s} className="tabular rounded-sm px-1.5 py-0.5 text-white" style={{ backgroundColor: heatColor(s) }}>
          {formatPercent(s, locale, { digits: 0 })}
        </span>
      ))}
    </div>
  );
}

export function TopMovers({ className, wide }: { className?: string; /** Gainers beside losers. */ wide?: boolean }) {
  const t = useTranslations("pulse");
  // Shares the heatmap request: same key, so it is fetched once for both cards.
  const q = useQuery({ queryKey: ["market", "heatmap"], queryFn: () => api<Heatmap>("market/heatmap"), refetchInterval: HEATMAP_REFRESH_MS });
  return (
    <Card aria-labelledby="movers-title" className={className}>
      <CardTitle id="movers-title">{t("movers")}</CardTitle>
      <p className="-mt-2 mb-3 text-sm text-slate-600 dark:text-slate-400">{t("moversHint")}</p>
      {q.isPending ? (
        <LoadingRows rows={6} />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <div className={wide ? "grid gap-x-8 gap-y-4 md:grid-cols-2" : "space-y-4"}>
          <MoverList title={t("gainers")} items={q.data.gainers} testid="gainers" />
          <MoverList title={t("losers")} items={q.data.losers} testid="losers" />
        </div>
      )}
    </Card>
  );
}

function MoverList({ title, items, testid }: { title: string; items: HeatmapItem[]; testid: string }) {
  const t = useTranslations("pulse");
  return (
    <div>
      <h3 className="mb-1 text-xs font-semibold tracking-wide text-slate-500 uppercase dark:text-slate-400">{title}</h3>
      {items.length === 0 ? (
        <p className="py-2 text-sm text-slate-600 dark:text-slate-400">{t("noMovers")}</p>
      ) : (
        <ol className="divide-y divide-(--panel-line)" data-testid={testid}>
          {items.map((i) => (
            <li key={i.symbol}>
              <Link href={`/stocks/${seg(i.symbol)}`} className="flex items-center gap-3 row-link px-1 py-2">
                <span className="min-w-0 flex-1">
                  <span className="block font-semibold text-slate-900 dark:text-slate-100">{i.symbol}</span>
                  <span className="block truncate text-xs text-slate-600 dark:text-slate-400">{i.name}</span>
                </span>
                <span className="text-right text-sm">
                  <Price value={i.quote?.price} className="block font-medium" />
                  <PriceChange pct={i.quote?.change_pct} showAbsolute={false} className="text-xs" />
                </span>
              </Link>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

/** Market news when `symbol` is omitted, else headlines about that company. */
export function NewsCard({ symbol, className, limit }: { symbol?: string; className?: string; limit?: number }) {
  const t = useTranslations("pulse");
  const path = symbol ? `stocks/${seg(symbol)}/news` : "market/news";
  const q = useQuery({ queryKey: ["news", symbol ?? "market"], queryFn: () => api<NewsResponse>(path), refetchInterval: NEWS_REFRESH_MS });
  const id = symbol ? "stock-news-title" : "market-news-title";
  return (
    <Card aria-labelledby={id} className={className}>
      <CardTitle id={id}>{symbol ? t("companyNews") : t("marketNews")}</CardTitle>
      {q.isPending ? (
        <LoadingRows rows={4} />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : q.data.items.length === 0 ? (
        <EmptyState icon={<Newspaper className="size-6" />} title={t("noNews")} />
      ) : (
        <>
          <ul className="divide-y divide-(--panel-line)" data-testid="news-list">
            {q.data.items.slice(0, limit).map((n) => (
              <NewsRow key={n.id} n={n} />
            ))}
          </ul>
          <p className="mt-3 text-xs text-slate-600 dark:text-slate-400">{t("newsNote")}</p>
        </>
      )}
    </Card>
  );
}

function safeUrl(url: string): string | null {
  try {
    const u = new URL(url);
    return u.protocol === "https:" || u.protocol === "http:" ? u.href : null;
  } catch {
    return null;
  }
}

function NewsRow({ n }: { n: NewsItem }) {
  const t = useTranslations("pulse");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const href = safeUrl(n.url);
  if (!href) return null;
  return (
    <li className="py-3 first:pt-0">
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer nofollow"
        className="group block"
      >
        <span className="font-medium text-slate-900 group-hover:text-brand-700 group-hover:underline dark:text-slate-100 dark:group-hover:text-brand-100">
          {n.headline}
          <ExternalLink className="ml-1 inline size-3.5 align-baseline opacity-60" aria-hidden />
          <span className="sr-only"> ({t("opensInNewTab")})</span>
        </span>
        {n.summary && <span className="mt-1 line-clamp-2 block text-sm text-slate-600 dark:text-slate-400">{n.summary}</span>}
        <span className="mt-1 block text-xs text-slate-600 dark:text-slate-400">
          {[n.source, formatRelative(n.published_at, locale, new Date(), timeZone)].filter(Boolean).join(" · ")}
        </span>
      </a>
    </li>
  );
}
