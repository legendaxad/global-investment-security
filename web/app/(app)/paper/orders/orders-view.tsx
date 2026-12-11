"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { ArrowLeft, FlaskConical } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";

import { OrdersTable } from "@/components/paper";
import { SimulationBanner } from "@/components/simulation-banner";
import { Button, Card, EmptyState, ErrorBox, LoadingRows, PageTitle, Select } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { useTimeZone } from "@/lib/hooks";
import { PAPER_ORDER_STATUSES, type PaperOrderStatus, type PaperOrdersPage } from "@/lib/types";

export function PaperOrdersView() {
  const t = useTranslations("paper");
  const tErr = useTranslations("errors");
  const timeZone = useTimeZone();
  const id = useId();
  const [status, setStatus] = useState<PaperOrderStatus | "">("");
  const orders = useInfiniteQuery({
    queryKey: ["paper", "orders", status],
    queryFn: ({ pageParam }) =>
      api<PaperOrdersPage>("paper/orders", { query: { status: status || undefined, cursor: pageParam ?? undefined, limit: 50 } }),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => last.next_cursor,
  });

  if (orders.error instanceof ApiError && orders.error.code === "paper_disabled") {
    return <EmptyState icon={<FlaskConical className="size-8" />} title={tErr("paper_disabled")} />;
  }
  const items = orders.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="space-y-5">
      <Link href="/paper" className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white">
        <ArrowLeft className="size-4" aria-hidden />
        {t("backToPortfolio")}
      </Link>
      <PageTitle>{t("ordersTitle")}</PageTitle>
      <SimulationBanner />
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("ordersSubtitle")}</p>
      <div className="max-w-xs space-y-1.5">
        <label htmlFor={id} className="block text-sm font-medium text-slate-800 dark:text-slate-200">
          {t("filterStatus")}
        </label>
        <Select id={id} value={status} onChange={(e) => setStatus(e.target.value as PaperOrderStatus | "")}>
          <option value="">{t("allStatuses")}</option>
          {PAPER_ORDER_STATUSES.map((s) => (
            <option key={s} value={s}>
              {t(`statuses.${s}`)}
            </option>
          ))}
        </Select>
      </div>
      <Card>
        {orders.isPending && <LoadingRows rows={4} />}
        {orders.isError && <ErrorBox error={orders.error} onRetry={() => void orders.refetch()} />}
        {orders.isSuccess && items.length === 0 && <p className="text-sm text-slate-600 dark:text-slate-400">{t("noOrders")}</p>}
        {items.length > 0 && <OrdersTable orders={items} timeZone={timeZone} withCancel />}
        {orders.hasNextPage && (
          <Button variant="secondary" className="mt-4" loading={orders.isFetchingNextPage} onClick={() => void orders.fetchNextPage()}>
            {t("loadMore")}
          </Button>
        )}
      </Card>
    </div>
  );
}
