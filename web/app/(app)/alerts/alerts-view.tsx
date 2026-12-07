"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Pause, Pencil, Play, Siren, Trash2 } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";

import { AlertForm } from "@/components/alert-form";
import { Disclaimer } from "@/components/market";
import { Button, Card, CardTitle, EmptyState, ErrorBox, Field, Input, LoadingRows, PageTitle, describedBy } from "@/components/ui";
import { alertSummary } from "@/lib/alert-summary";
import { api, seg } from "@/lib/api";
import { formatDateTime, formatPrice } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";
import { alertEditSchema } from "@/lib/schemas";
import type { Alert } from "@/lib/types";
import { zodResolver } from "@/lib/zod-resolver";

export function AlertsView() {
  const t = useTranslations("alerts");
  const q = useQuery({ queryKey: ["alerts"], queryFn: () => api<{ items: Alert[] }>("alerts"), refetchInterval: 60_000 });
  const active = q.data?.items.filter((a) => a.is_active) ?? [];
  const paused = q.data?.items.filter((a) => !a.is_active) ?? [];
  return (
    <>
      <PageTitle>{t("title")}</PageTitle>
      <div className="grid gap-5 lg:grid-cols-5">
        <div className="space-y-5 lg:col-span-3">
          {q.isPending ? (
            <Card>
              <LoadingRows rows={4} />
            </Card>
          ) : q.isError ? (
            <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
          ) : (
            <>
              <AlertGroup id="active" title={t("active")} alerts={active} empty={t("noActive")} />
              <AlertGroup id="paused" title={t("paused")} alerts={paused} empty={t("noPaused")} />
            </>
          )}
          <Disclaimer />
        </div>
        <Card aria-labelledby="new-alert" className="h-fit lg:col-span-2">
          <CardTitle id="new-alert">{t("new")}</CardTitle>
          <AlertForm />
        </Card>
      </div>
    </>
  );
}

function AlertGroup({ id, title, alerts, empty }: { id: string; title: string; alerts: Alert[]; empty: string }) {
  return (
    <Card aria-labelledby={`${id}-title`}>
      <CardTitle id={`${id}-title`}>
        {title} <span className="text-sm font-normal text-slate-500">({alerts.length})</span>
      </CardTitle>
      {alerts.length === 0 ? (
        <EmptyState icon={<Siren className="size-6" />} title={empty} />
      ) : (
        <ul className="divide-y divide-slate-200 dark:divide-slate-800" data-testid={`alerts-${id}`}>
          {alerts.map((a) => (
            <AlertRow key={a.id} alert={a} />
          ))}
        </ul>
      )}
    </Card>
  );
}

function AlertRow({ alert }: { alert: Alert }) {
  const t = useTranslations("alerts");
  const ts = useTranslations("alerts.summary");
  const tc = useTranslations("common");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const summary = alertSummary(alert, (k, v) => ts(k as never, v as never), locale);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["alerts"] });

  const toggle = useMutation({
    mutationFn: () => api<Alert>(`alerts/${seg(alert.id)}`, { method: "PATCH", body: { is_active: !alert.is_active } }),
    onSuccess: refresh,
  });
  const remove = useMutation({ mutationFn: () => api(`alerts/${seg(alert.id)}`, { method: "DELETE" }), onSuccess: refresh });
  const error = toggle.error ?? remove.error;

  return (
    <li className="py-3" data-testid="alert-row">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-0 flex-1">
          <Link href={`/stocks/${seg(alert.symbol)}`} className="font-medium text-slate-900 hover:text-brand-700 dark:text-white">
            {summary}
          </Link>
          <p className="mt-0.5 flex flex-wrap gap-x-2 text-xs text-slate-500 dark:text-slate-400">
            <span className="tabular">{t("current", { price: formatPrice(alert.current_price, locale) })}</span>
            <span aria-hidden>·</span>
            <span>{alert.last_triggered_at ? t("lastTriggered", { time: formatDateTime(alert.last_triggered_at, locale, timeZone) }) : t("neverTriggered")}</span>
          </p>
        </div>
        <div className="flex items-center gap-1">
          <Button size="sm" variant="ghost" onClick={() => setEditing((v) => !v)} aria-expanded={editing} aria-label={t("editLabel", { summary })}>
            <Pencil className="size-4" aria-hidden />
          </Button>
          <Button size="sm" variant="secondary" loading={toggle.isPending} onClick={() => toggle.mutate()}>
            {alert.is_active ? <Pause className="size-4" aria-hidden /> : <Play className="size-4" aria-hidden />}
            {alert.is_active ? t("pause") : t("resume")}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            loading={remove.isPending}
            aria-label={t("deleteLabel", { summary })}
            onClick={() => {
              if (window.confirm(t("confirmDelete", { summary }))) remove.mutate();
            }}
          >
            <Trash2 className="size-4 text-red-600" aria-hidden />
          </Button>
        </div>
      </div>
      {editing && <EditAlert alert={alert} onDone={() => setEditing(false)} cancelLabel={tc("cancel")} />}
      {error && (
        <div className="mt-2">
          <ErrorBox error={error} />
        </div>
      )}
    </li>
  );
}

function EditAlert({ alert, onDone, cancelLabel }: { alert: Alert; onDone: () => void; cancelLabel: string }) {
  const t = useTranslations("alerts");
  const tc = useTranslations("common");
  const uid = useId();
  const queryClient = useQueryClient();
  const pct = alert.condition === "pct_change_up" || alert.condition === "pct_change_down";
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(alertEditSchema),
    defaultValues: { condition: alert.condition, threshold: String(alert.threshold), cooldown_minutes: alert.cooldown_minutes as unknown as number },
  });
  const save = useMutation({
    mutationFn: (v: { threshold: number; cooldown_minutes: number }) =>
      api<Alert>(`alerts/${seg(alert.id)}`, { method: "PATCH", body: { threshold: String(v.threshold), cooldown_minutes: v.cooldown_minutes } }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["alerts"] });
      onDone();
    },
  });
  return (
    <form onSubmit={handleSubmit((v) => save.mutate(v))} noValidate className="mt-3 space-y-3 rounded-lg bg-slate-50 p-3 dark:bg-slate-800/50">
      <input type="hidden" {...register("condition")} />
      <div className="grid gap-3 sm:grid-cols-2">
        <Field id={`${uid}-th`} label={pct ? t("thresholdPct") : t("thresholdPrice")} error={errors.threshold?.message}>
          <Input {...register("threshold")} {...describedBy(`${uid}-th`, errors.threshold?.message)} inputMode="decimal" />
        </Field>
        <Field id={`${uid}-cd`} label={t("cooldown")} error={errors.cooldown_minutes?.message}>
          <Input {...register("cooldown_minutes")} {...describedBy(`${uid}-cd`, errors.cooldown_minutes?.message)} type="number" min={5} max={1440} inputMode="numeric" />
        </Field>
      </div>
      {save.isError && <ErrorBox error={save.error} />}
      <div className="flex gap-2">
        <Button type="submit" size="sm" loading={save.isPending}>
          {save.isPending ? tc("saving") : tc("save")}
        </Button>
        <Button size="sm" variant="ghost" onClick={onDone}>
          {cancelLabel}
        </Button>
      </div>
    </form>
  );
}
