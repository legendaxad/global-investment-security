"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";

import { api } from "@/lib/api";
import { formatDateTime, formatPercent, formatPrice } from "@/lib/format";
import type { PaperOrder } from "@/lib/types";

import { Button, ErrorBox, cx } from "./ui";

export const paperPortfolioKey = ["paper", "portfolio"] as const;

/** Signed money, green for gains and red for losses (with the sign, so not colour alone). */
export function PnL({ value, pct, className }: { value: number | null; pct?: number | null; className?: string }) {
  const locale = useLocale();
  if (value === null) return <span className={className}>—</span>;
  const sign = value > 0 ? "+" : value < 0 ? "−" : "";
  return (
    <span
      className={cx(
        "tabular-nums",
        value > 0 && "text-emerald-700 dark:text-emerald-400",
        value < 0 && "text-red-700 dark:text-red-400",
        className,
      )}
    >
      {sign}
      {formatPrice(Math.abs(value), locale)}
      {pct !== undefined && pct !== null && ` (${formatPercent(pct, locale, { digits: 2 })})`}
    </span>
  );
}

export function OrderStatus({ order }: { order: PaperOrder }) {
  const t = useTranslations("paper");
  const reason = order.reject_reason ?? "other";
  return (
    <span>
      {t(`statuses.${order.status}` as never)}
      {order.status === "rejected" && (
        <span className="text-slate-500 dark:text-slate-400">
          {" "}
          · {t(`reasons.${["insufficient_cash", "insufficient_shares", "position_limit", "reset"].includes(reason) ? reason : "other"}` as never)}
        </span>
      )}
    </span>
  );
}

/** One order as a table row (pending list and history). */
export function OrderRow({ order, timeZone, withCancel }: { order: PaperOrder; timeZone: string; withCancel?: boolean }) {
  const t = useTranslations("paper");
  const locale = useLocale();
  const queryClient = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => api<PaperOrder>(`paper/orders/${order.id}`, { method: "DELETE" }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["paper"] }),
  });
  const filled = order.status === "filled";
  return (
    <tr data-testid={`paper-order-${order.id}`} data-status={order.status} className="border-t border-slate-100 align-top dark:border-slate-800">
      <td className="py-2 pr-3 font-medium">
        <span className={order.side === "buy" ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400"}>
          {t(`sides.${order.side}`)}
        </span>{" "}
        {order.qty} {order.symbol}
      </td>
      <td className="py-2 pr-3">
        <OrderStatus order={order} />
      </td>
      <td className="py-2 pr-3 tabular-nums">{formatPrice(filled ? order.fill_price : order.est_price, locale)}</td>
      <td className="py-2 pr-3 text-xs text-slate-600 dark:text-slate-400">
        {order.status === "pending" ? (
          <>
            {t("fillsAfter")}: <time dateTime={order.fill_after}>{formatDateTime(order.fill_after, locale, timeZone)}</time>
          </>
        ) : (
          <time dateTime={order.closed_at ?? order.submitted_at}>{formatDateTime(order.closed_at ?? order.submitted_at, locale, timeZone)}</time>
        )}
        {filled && order.fee !== null && (
          <span className="block">
            {t("fee")}: {formatPrice(order.fee, locale)}
            {order.realized_pnl !== null && (
              <>
                {" · "}
                {t("realized")}: <PnL value={order.realized_pnl} />
              </>
            )}
          </span>
        )}
      </td>
      {withCancel && (
        <td className="py-2 text-right">
          {order.status === "pending" && (
            <Button size="sm" variant="secondary" loading={cancel.isPending} onClick={() => cancel.mutate()}>
              {cancel.isPending ? t("cancelling") : t("cancel")}
            </Button>
          )}
          {cancel.isError && (
            <div className="mt-2 text-left">
              <ErrorBox error={cancel.error} />
            </div>
          )}
        </td>
      )}
    </tr>
  );
}

export function OrdersTable({ orders, timeZone, withCancel }: { orders: PaperOrder[]; timeZone: string; withCancel?: boolean }) {
  const t = useTranslations("paper");
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-slate-500 dark:text-slate-400">
            <th className="pb-2 pr-3 font-medium">{t("side")}</th>
            <th className="pb-2 pr-3 font-medium">{t("status")}</th>
            <th className="pb-2 pr-3 font-medium">{t("fillPrice")}</th>
            <th className="pb-2 pr-3 font-medium">{t("submitted")}</th>
            {withCancel && <th className="pb-2" />}
          </tr>
        </thead>
        <tbody>
          {orders.map((o) => (
            <OrderRow key={o.id} order={o} timeZone={timeZone} withCancel={withCancel} />
          ))}
        </tbody>
      </table>
    </div>
  );
}
