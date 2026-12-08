"use client";

import { RefreshCw } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button, Card, ErrorBox, LoadingRows, PageTitle, cx } from "@/components/ui";
import { SECTIONS, cardLines, levelClasses, sectionLevel, type StatusSnapshot } from "@/lib/admin";
import { formatDateTime } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";

import { LevelDot, useAdminQuery } from "./admin-shell";

const REFRESH_MS = 30_000;

export function StatusView() {
  const t = useTranslations("admin");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const status = useAdminQuery<StatusSnapshot>(["admin", "status"], "admin/status", undefined, REFRESH_MS);

  return (
    <>
      <PageTitle
        action={
          <Button size="sm" variant="secondary" onClick={() => void status.refetch()} loading={status.isFetching}>
            <RefreshCw className="size-4" aria-hidden />
            {t("refresh")}
          </Button>
        }
      >
        {t("statusTitle")}
      </PageTitle>
      {status.isPending ? (
        <LoadingRows rows={6} />
      ) : status.isError ? (
        <ErrorBox error={status.error} onRetry={() => void status.refetch()} />
      ) : (
        <>
          <p className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-slate-600 dark:text-slate-400">
            <LevelDot level={status.data.level} label={t(`level_${status.data.level}`)} />
            <span>{t("updated", { time: formatDateTime(status.data.generated_at, locale, timeZone) })}</span>
            <span>{t("autoRefresh")}</span>
          </p>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {SECTIONS.map((section) => {
              const level = sectionLevel(status.data, section);
              return (
                <Card key={section} className={cx("border-l-4", levelClasses(level).border)} data-testid={`status-${section}`}>
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <h2 className="font-semibold">{t(`section_${section}`)}</h2>
                    <LevelDot level={level} label={t(`level_${level}`)} />
                  </div>
                  <dl className="space-y-1 text-sm">
                    {cardLines(status.data, section).map(([label, value]) => (
                      <div key={label} className="flex justify-between gap-3">
                        <dt className="text-slate-600 dark:text-slate-400">{label.startsWith("@") ? label.slice(1) : t(`line_${label}` as never)}</dt>
                        <dd className="tabular truncate text-right font-medium" title={value}>{value}</dd>
                      </div>
                    ))}
                  </dl>
                  {section === "services" && <ServiceDetails snapshot={status.data} />}
                  {section === "providers" && <ProviderErrors snapshot={status.data} />}
                </Card>
              );
            })}
          </div>
          <Card className="mt-4">
            <h2 className="mb-2 font-semibold">{t("recentEvents")}</h2>
            <ul className="divide-y divide-slate-200 text-sm dark:divide-slate-800">
              {status.data.security.recent_events.map((e) => (
                <li key={e.id} className="flex flex-wrap justify-between gap-x-3 py-1.5">
                  <span className="font-mono text-xs">{e.event}</span>
                  <span className="text-slate-600 dark:text-slate-400">{e.email ?? "—"}</span>
                  <span className="tabular text-xs text-slate-500">{formatDateTime(e.created_at, locale, timeZone)}</span>
                </li>
              ))}
            </ul>
          </Card>
        </>
      )}
    </>
  );
}

function ServiceDetails({ snapshot }: { snapshot: StatusSnapshot }) {
  const t = useTranslations("admin");
  return (
    <ul className="mt-2 space-y-1 text-xs text-slate-500 dark:text-slate-400">
      {snapshot.services.map((s) => (
        <li key={s.name} className="flex items-center gap-1.5">
          <span className={cx("inline-block size-2 rounded-full", levelClasses(s.level).dot)} aria-hidden />
          <span className="font-medium">{s.name}</span>
          <span className="truncate">{s.level === "error" ? t("stale") : s.detail ?? t("level_ok")}</span>
        </li>
      ))}
    </ul>
  );
}

function ProviderErrors({ snapshot }: { snapshot: StatusSnapshot }) {
  const t = useTranslations("admin");
  const errors = snapshot.providers.items.filter((p) => p.last_error);
  if (!errors.length) return null;
  return (
    <ul className="mt-2 space-y-1 text-xs text-slate-500 dark:text-slate-400">
      {errors.map((p) => (
        <li key={p.name} className="truncate" title={p.last_error!.error}>
          {t("lastError", { name: p.name })}: {p.last_error!.error}
        </li>
      ))}
    </ul>
  );
}
