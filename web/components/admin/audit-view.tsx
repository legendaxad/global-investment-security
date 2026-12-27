"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { ScrollText } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";

import { Button, Card, EmptyState, ErrorBox, Input, LoadingRows, PageTitle, Select } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { AUDIT_EVENTS, auditQuery, type AuditFilters, type AuditPage } from "@/lib/admin";
import { formatDateTime } from "@/lib/format";
import { useDebounced, useTimeZone } from "@/lib/hooks";

import { useOnLocked } from "./admin-shell";

const EMPTY: AuditFilters = { event: "", email: "", since: "", until: "" };

export function AuditView() {
  const t = useTranslations("admin");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const onLocked = useOnLocked();
  const ids = { event: useId(), email: useId(), since: useId(), until: useId() };
  const [filters, setFilters] = useState<AuditFilters>(EMPTY);
  const applied = useDebounced(filters, 300);
  const audit = useInfiniteQuery({
    queryKey: ["admin", "audit", applied],
    queryFn: ({ pageParam }) => api<AuditPage>("admin/audit", { query: auditQuery(applied, pageParam) }),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => last.next_cursor,
    retry: false,
  });
  useEffect(() => {
    if (audit.error instanceof ApiError && audit.error.code === "admin_password_required") onLocked();
  }, [audit.error, onLocked]);
  const set = (key: keyof AuditFilters) => (e: { target: { value: string } }) => setFilters({ ...filters, [key]: e.target.value });
  const items = audit.data?.pages.flatMap((p) => p.items) ?? [];

  return (
    <>
      <PageTitle>{t("auditTitle")}</PageTitle>
      <Card className="mb-3">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-1">
            <label htmlFor={ids.event} className="text-sm font-medium">{t("event")}</label>
            <Select id={ids.event} value={filters.event} onChange={set("event")}>
              <option value="">{t("filterAll")}</option>
              {AUDIT_EVENTS.map((e) => (
                <option key={e} value={e}>{e}</option>
              ))}
            </Select>
          </div>
          <div className="space-y-1">
            <label htmlFor={ids.email} className="text-sm font-medium">{t("userEmail")}</label>
            <Input id={ids.email} type="email" value={filters.email} onChange={set("email")} />
          </div>
          <div className="space-y-1">
            <label htmlFor={ids.since} className="text-sm font-medium">{t("from")}</label>
            <Input id={ids.since} type="date" value={filters.since} onChange={set("since")} />
          </div>
          <div className="space-y-1">
            <label htmlFor={ids.until} className="text-sm font-medium">{t("to")}</label>
            <Input id={ids.until} type="date" value={filters.until} onChange={set("until")} />
          </div>
        </div>
      </Card>
      {audit.isPending ? (
        <LoadingRows rows={6} />
      ) : audit.isError ? (
        <ErrorBox error={audit.error} onRetry={() => void audit.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState icon={<ScrollText className="size-6" />} title={t("noEvents")} />
      ) : (
        <Card>
          <ul className="divide-y divide-(--panel-line)" data-testid="audit-list">
            {items.map((e) => (
              <li key={e.id} className="py-2 text-sm">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="font-mono text-xs font-semibold">{e.event}</span>
                  <span className="tabular text-xs text-slate-600 dark:text-slate-400">{formatDateTime(e.created_at, locale, timeZone)}</span>
                </div>
                <div className="flex flex-wrap gap-x-3 text-xs text-slate-600 dark:text-slate-400">
                  <span className="break-all">{e.email ?? "—"}</span>
                  {e.ip && <span className="font-mono">{e.ip}</span>}
                  {e.details && <span className="break-all font-mono">{JSON.stringify(e.details)}</span>}
                </div>
              </li>
            ))}
          </ul>
          {audit.hasNextPage && (
            <div className="mt-3 text-center">
              <Button size="sm" variant="secondary" loading={audit.isFetchingNextPage} onClick={() => void audit.fetchNextPage()}>
                {t("loadMore")}
              </Button>
            </div>
          )}
        </Card>
      )}
    </>
  );
}
