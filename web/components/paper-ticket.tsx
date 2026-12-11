"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState } from "react";

import { api } from "@/lib/api";
import { formatDateTime, formatPrice } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";
import { newClientOrderId } from "@/lib/paper-text";
import type { PaperEstimate, PaperOrder, PaperPortfolio, PaperSide } from "@/lib/types";

import { paperPortfolioKey } from "./paper";
import { SimulationBanner } from "./simulation-banner";
import { Button, ErrorBox, Field, Input, Notice, cx, describedBy } from "./ui";

/** Whole shares between 1 and `max`, or null. */
export function parseQty(text: string, max: number): number | null {
  if (!/^\d{1,9}$/.test(text.trim())) return null;
  const n = Number(text.trim());
  return n >= 1 && n <= max ? n : null;
}

/** Simulated market order for one stock: estimate → "Simulation · virtual money" confirmation → place. */
export function PaperTicket({ symbol }: { symbol: string }) {
  const t = useTranslations("paper");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const uid = useId();
  const queryClient = useQueryClient();
  const portfolio = useQuery({ queryKey: paperPortfolioKey, queryFn: () => api<PaperPortfolio>("paper/portfolio") });
  const rules = portfolio.data?.rules;
  const maxQty = rules?.max_qty ?? 1_000_000;

  const [side, setSide] = useState<PaperSide>("buy");
  const [qtyText, setQtyText] = useState("1");
  const [qtyError, setQtyError] = useState<string | undefined>();
  const [estimate, setEstimate] = useState<PaperEstimate | null>(null);
  const [clientOrderId, setClientOrderId] = useState<string | null>(null);

  const preview = useMutation({
    mutationFn: (body: { symbol: string; side: PaperSide; qty: number }) =>
      api<PaperEstimate>("paper/orders/preview", { method: "POST", body }),
    onSuccess: (est) => {
      setEstimate(est);
      setClientOrderId(newClientOrderId());
    },
  });
  const place = useMutation({
    mutationFn: (body: { symbol: string; side: PaperSide; qty: number; client_order_id: string }) =>
      api<PaperOrder>("paper/orders", { method: "POST", body }),
    onSuccess: () => {
      setEstimate(null);
      setClientOrderId(null);
      void queryClient.invalidateQueries({ queryKey: ["paper"] });
    },
  });

  function change() {
    setEstimate(null);
    setClientOrderId(null);
    preview.reset();
  }

  function onPreview(e: React.FormEvent) {
    e.preventDefault();
    place.reset();
    const qty = parseQty(qtyText, maxQty);
    if (qty === null) {
      setQtyError("errors.paper_bad_qty");
      return;
    }
    setQtyError(undefined);
    preview.mutate({ symbol, side, qty });
  }

  const held = portfolio.data?.positions.find((p) => p.symbol === symbol);
  const f = (name: string) => `${uid}-${name}`;

  return (
    <div className="space-y-4" data-testid="paper-ticket">
      <SimulationBanner compact />
      {rules && <p className="text-sm text-slate-600 dark:text-slate-400">{t("ticketText", { delay: rules.fill_delay_minutes })}</p>}
      {portfolio.data && (
        <p className="text-xs text-slate-500 dark:text-slate-400">
          {t("available")}: <span className="tabular-nums">{formatPrice(portfolio.data.available_cash, locale)}</span>
          {held && (
            <>
              {" · "}
              {t("qty")}: <span className="tabular-nums">{held.qty - held.reserved_qty}</span>
            </>
          )}
        </p>
      )}

      {!estimate ? (
        <form onSubmit={onPreview} noValidate className="space-y-4">
          <fieldset>
            <legend className="mb-1.5 block text-sm font-medium text-slate-800 dark:text-slate-200">{t("side")}</legend>
            <div className="inline-flex rounded-lg border border-slate-300 p-0.5 dark:border-slate-700" role="radiogroup">
              {(["buy", "sell"] as const).map((s) => (
                <label
                  key={s}
                  className={cx(
                    "cursor-pointer rounded-md px-4 py-2 text-sm font-medium has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-brand-500",
                    side === s
                      ? s === "buy"
                        ? "bg-emerald-600 text-white"
                        : "bg-red-600 text-white"
                      : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800",
                  )}
                >
                  <input type="radio" name={f("side")} value={s} checked={side === s} onChange={() => setSide(s)} className="sr-only" />
                  {t(s)}
                </label>
              ))}
            </div>
          </fieldset>
          <Field id={f("qty")} label={t("quantity")} error={qtyError}>
            <Input
              {...describedBy(f("qty"), qtyError)}
              value={qtyText}
              onChange={(e) => setQtyText(e.target.value)}
              inputMode="numeric"
              autoComplete="off"
              className="max-w-40"
            />
          </Field>
          {preview.isError && <ErrorBox error={preview.error} />}
          {place.isError && <ErrorBox error={place.error} />}
          {place.isSuccess && (
            <Notice kind="success">
              {t("placed", { time: formatDateTime(place.data.fill_after, locale, timeZone) })}{" "}
              <Link href="/paper" className="font-medium underline">
                {t("openPortfolio")}
              </Link>
            </Notice>
          )}
          <Button type="submit" loading={preview.isPending}>
            {preview.isPending ? t("estimating") : t("preview")}
          </Button>
        </form>
      ) : (
        <div className="space-y-4">
          <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1.5 text-sm" data-testid="paper-estimate">
            <Row label={t("quotePrice")}>{formatPrice(estimate.quote_price, locale)}</Row>
            <Row label={t("execPrice")}>{formatPrice(estimate.price, locale)}</Row>
            <Row label={t("estAmount")}>{formatPrice(estimate.amount, locale)}</Row>
            <Row label={rules ? t("estFee", { rate: rules.fee_rate * 100, min: formatPrice(rules.fee_min, locale) }) : t("fee")}>
              {formatPrice(estimate.fee, locale)}
            </Row>
            <Row label={estimate.side === "buy" ? t("estTotalBuy") : t("estTotalSell")} strong>
              {formatPrice(estimate.total, locale)}
            </Row>
            {estimate.side === "buy" && <Row label={t("estReserve")}>{formatPrice(estimate.reserve, locale)}</Row>}
            <Row label={t("estFillAfter")}>{formatDateTime(estimate.fill_after, locale, timeZone)}</Row>
          </dl>
          {estimate.quote_stale && <p className="text-xs text-amber-700 dark:text-amber-300">{t("staleQuote")}</p>}
          <div
            role="group"
            aria-labelledby={f("confirm")}
            className="space-y-3 rounded-lg border-2 border-amber-400 bg-amber-50 p-3 dark:border-amber-700 dark:bg-amber-950/40"
          >
            <p id={f("confirm")} className="font-semibold text-amber-900 dark:text-amber-200">
              {t("confirmTitle")}
            </p>
            <p className="text-sm text-amber-900 dark:text-amber-200">
              {t("confirmText", { side: t(`sides.${estimate.side}`), qty: estimate.qty, symbol: estimate.symbol })}
            </p>
            {place.isError && <ErrorBox error={place.error} />}
            <div className="flex flex-wrap gap-2">
              <Button
                loading={place.isPending}
                onClick={() =>
                  clientOrderId &&
                  place.mutate({ symbol: estimate.symbol, side: estimate.side, qty: estimate.qty, client_order_id: clientOrderId })
                }
              >
                {place.isPending ? t("placing") : t("place")}
              </Button>
              <Button variant="secondary" onClick={change} disabled={place.isPending}>
                {t("back")}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function Row({ label, children, strong }: { label: string; children: React.ReactNode; strong?: boolean }) {
  return (
    <>
      <dt className={cx("text-slate-600 dark:text-slate-400", strong && "font-medium text-slate-900 dark:text-white")}>{label}</dt>
      <dd className={cx("text-right tabular-nums", strong && "font-semibold")}>{children}</dd>
    </>
  );
}
