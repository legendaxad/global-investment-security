"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Ticket } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";

import { Button, Card, CardTitle, EmptyState, ErrorBox, Field, Input, LoadingRows, Notice, PageTitle, Select, cx, describedBy } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { inviteChipClasses, type CreatedInvite, type Invite, type InviteStatus } from "@/lib/admin";
import { formatDate, formatDateTime } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";
import { INVITE_DAY_CHOICES, inviteCreateSchema } from "@/lib/schemas";
import { zodResolver } from "@/lib/zod-resolver";

import { ConfirmButton, LinkActions, useAdminQuery } from "./admin-shell";

const FILTERS = ["all", "unused", "used", "expired", "revoked"] as const;
type Filter = (typeof FILTERS)[number];

export function StatusChip({ status }: { status: InviteStatus }) {
  const t = useTranslations("admin");
  return (
    <span className={cx("inline-flex rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset", inviteChipClasses(status))}>
      {t(`invite_${status}`)}
    </span>
  );
}

export function InvitesView() {
  const t = useTranslations("admin");
  const [filter, setFilter] = useState<Filter>("all");
  const [created, setCreated] = useState<CreatedInvite[]>([]);
  const invites = useAdminQuery<{ items: Invite[] }>(["admin", "invites"], "admin/invites", filter === "all" ? undefined : { status: filter });

  return (
    <>
      <PageTitle>{t("invitesTitle")}</PageTitle>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,22rem)_1fr]">
        <div className="space-y-4">
          <CreateInvites onCreated={setCreated} />
          {created.length > 0 && (
            <Card aria-live="polite">
              <CardTitle>{t("newLinks", { count: created.length })}</CardTitle>
              <Notice>{t("shownOnce")}</Notice>
              <ul className="mt-3 space-y-4">
                {created.map((invite) => (
                  <li key={invite.id}>
                    <LinkActions link={invite.link} code={invite.code} />
                  </li>
                ))}
              </ul>
            </Card>
          )}
        </div>
        <Card>
          <div role="group" aria-label={t("filter")} className="mb-3 flex flex-wrap gap-1.5">
            {FILTERS.map((f) => (
              <button
                key={f}
                type="button"
                aria-pressed={filter === f}
                onClick={() => setFilter(f)}
                className={cx(
                  "min-h-9 rounded-full px-3 text-sm font-medium",
                  filter === f ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200",
                )}
              >
                {f === "all" ? t("filterAll") : t(`invite_${f}`)}
              </button>
            ))}
          </div>
          {invites.isPending ? (
            <LoadingRows />
          ) : invites.isError ? (
            <ErrorBox error={invites.error} onRetry={() => void invites.refetch()} />
          ) : invites.data.items.length === 0 ? (
            <EmptyState icon={<Ticket className="size-6" />} title={t("noInvites")} />
          ) : (
            <ul className="divide-y divide-slate-200 dark:divide-slate-800" data-testid="invite-list">
              {invites.data.items.map((invite) => (
                <InviteRow key={invite.id} invite={invite} />
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}

function CreateInvites({ onCreated }: { onCreated: (items: CreatedInvite[]) => void }) {
  const t = useTranslations("admin");
  const tc = useTranslations("common");
  const queryClient = useQueryClient();
  const ids = { count: useId(), days: useId(), note: useId() };
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm({ resolver: zodResolver(inviteCreateSchema), defaultValues: { count: "1", days: "14" as const, note: "" } });
  const create = useMutation({
    mutationFn: (v: { count: string; days: (typeof INVITE_DAY_CHOICES)[number]; note: string }) =>
      api<{ items: CreatedInvite[] }>("admin/invites", {
        method: "POST",
        body: { count: Number(v.count), days: v.days === "never" ? null : Number(v.days), note: v.note || null },
      }),
    onSuccess: (data) => {
      onCreated(data.items);
      reset({ count: "1", days: "14", note: "" });
      void queryClient.invalidateQueries({ queryKey: ["admin", "invites"] });
    },
  });
  return (
    <Card>
      <CardTitle>{t("createInvites")}</CardTitle>
      <form onSubmit={handleSubmit((v) => create.mutate(v))} noValidate className="space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <Field id={ids.count} label={t("count")} error={errors.count?.message}>
            <Input {...register("count")} {...describedBy(ids.count, errors.count?.message)} inputMode="numeric" maxLength={2} />
          </Field>
          <Field id={ids.days} label={t("validFor")}>
            <Select {...register("days")} id={ids.days}>
              {INVITE_DAY_CHOICES.map((d) => (
                <option key={d} value={d}>
                  {d === "never" ? t("noExpiry") : t("days", { count: Number(d) })}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Field id={ids.note} label={t("note")} hint={t("noteHint")} error={errors.note?.message}>
          <Input {...register("note")} {...describedBy(ids.note, errors.note?.message, true)} maxLength={100} />
        </Field>
        {create.isError && <ErrorBox error={create.error} />}
        <Button type="submit" loading={create.isPending} className="w-full">
          {tc("create")}
        </Button>
      </form>
    </Card>
  );
}

function InviteRow({ invite }: { invite: Invite }) {
  const t = useTranslations("admin");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const queryClient = useQueryClient();
  const revoke = useMutation({
    mutationFn: () => api<Invite>(`admin/invites/${seg(invite.id)}/revoke`, { method: "POST" }),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["admin", "invites"] }),
  });
  return (
    <li className="flex flex-wrap items-start justify-between gap-2 py-3" data-testid="invite-row" data-status={invite.status}>
      <div className="min-w-0 space-y-0.5">
        <p className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-sm">{invite.prefix ? `${invite.prefix}-…` : "…"}</span>
          <StatusChip status={invite.status} />
          {invite.note && <span className="truncate text-sm text-slate-600 dark:text-slate-400">{invite.note}</span>}
        </p>
        <p className="text-xs text-slate-500 dark:text-slate-400">
          {t("created", { date: formatDate(invite.created_at, locale, timeZone) })} ·{" "}
          {invite.expires_at ? t("expires", { date: formatDate(invite.expires_at, locale, timeZone) }) : t("noExpiry")}
        </p>
        {invite.status === "used" && (
          <p className="text-xs text-slate-600 dark:text-slate-300" data-testid="invite-used-by">
            {t("usedBy", { who: invite.used_by_email ?? "—", date: formatDateTime(invite.used_at, locale, timeZone) })}
          </p>
        )}
        {revoke.isError && <ErrorBox error={revoke.error} />}
      </div>
      {invite.status === "unused" && (
        <ConfirmButton label={t("revoke")} confirmLabel={t("revokeConfirm")} onConfirm={() => revoke.mutate()} pending={revoke.isPending} />
      )}
    </li>
  );
}
