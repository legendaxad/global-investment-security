"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Flag } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { Button, Card, EmptyState, ErrorBox, LoadingRows, PageTitle } from "@/components/ui";
import type { ReportedPost } from "@/lib/admin";
import { api, seg } from "@/lib/api";
import { formatDateTime } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";

import { ConfirmButton, useAdminQuery } from "./admin-shell";

export function ReportsView() {
  const t = useTranslations("admin");
  const reports = useAdminQuery<{ items: ReportedPost[] }>(["admin", "reports"], "admin/reports");
  return (
    <>
      <PageTitle>{t("reportsTitle")}</PageTitle>
      {reports.isPending ? (
        <LoadingRows />
      ) : reports.isError ? (
        <ErrorBox error={reports.error} onRetry={() => void reports.refetch()} />
      ) : reports.data.items.length === 0 ? (
        <EmptyState icon={<Flag className="size-6" />} title={t("noReports")} />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {reports.data.items.map((p) => (
            <ReportCard key={p.id} post={p} />
          ))}
        </div>
      )}
    </>
  );
}

function ReportCard({ post }: { post: ReportedPost }) {
  const t = useTranslations("admin");
  const tc = useTranslations("community");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const queryClient = useQueryClient();
  const resolve = useMutation({
    mutationFn: (action: "remove" | "dismiss") => api<void>(`admin/reports/${post.id}/${action}`, { method: "POST" }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["admin", "reports"] }),
  });
  return (
    <Card data-testid="report-card">
      <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2 text-sm">
        <span>
          <span className="font-semibold">{post.nickname ?? "—"}</span>{" "}
          <Link href={`/stocks/${seg(post.symbol)}`} className="font-medium text-brand-700 hover:underline dark:text-brand-100">
            {post.symbol}
          </Link>
        </span>
        <span className="text-xs text-slate-600 dark:text-slate-400">{formatDateTime(post.created_at, locale, timeZone)}</span>
      </div>
      <p className="break-all text-xs text-slate-600 dark:text-slate-400">{post.author_email}</p>
      <p className="mt-2 whitespace-pre-wrap text-sm [overflow-wrap:anywhere]">{post.body}</p>
      <p className="mt-2 text-xs font-medium text-amber-700 dark:text-amber-300">
        {t("reportCount", { count: post.reports })}:{" "}
        {Object.entries(post.reasons)
          .map(([reason, n]) => `${tc(`reason_${reason}` as never)} (${n})`)
          .join(", ")}
      </p>
      <div className="mt-3 flex flex-wrap gap-2">
        <ConfirmButton label={t("removePost")} confirmLabel={t("removePostConfirm")} pending={resolve.isPending} onConfirm={() => resolve.mutate("remove")} />
        <Button size="sm" variant="secondary" disabled={resolve.isPending} onClick={() => resolve.mutate("dismiss")}>
          {t("dismissReports")}
        </Button>
      </div>
      {resolve.isError && <div className="mt-2"><ErrorBox error={resolve.error} /></div>}
    </Card>
  );
}
