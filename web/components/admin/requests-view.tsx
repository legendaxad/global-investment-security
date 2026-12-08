"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Inbox } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState } from "react";

import { Button, Card, EmptyState, ErrorBox, Field, Input, LoadingRows, PageTitle, cx } from "@/components/ui";
import { api, seg } from "@/lib/api";
import type { AccessRequest, CreatedInvite } from "@/lib/admin";
import { formatDateTime } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";

import { LinkActions, useAdminQuery } from "./admin-shell";

export function RequestsView() {
  const t = useTranslations("admin");
  const [show, setShow] = useState<"pending" | "all">("pending");
  const requests = useAdminQuery<{ items: AccessRequest[] }>(["admin", "requests"], "admin/requests", { status: show });

  return (
    <>
      <PageTitle>{t("requestsTitle")}</PageTitle>
      <div role="group" aria-label={t("filter")} className="mb-3 flex gap-1.5">
        {(["pending", "all"] as const).map((s) => (
          <button
            key={s}
            type="button"
            aria-pressed={show === s}
            onClick={() => setShow(s)}
            className={cx(
              "min-h-9 rounded-full px-3 text-sm font-medium",
              show === s ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200",
            )}
          >
            {s === "pending" ? t("request_pending") : t("filterAll")}
          </button>
        ))}
      </div>
      {requests.isPending ? (
        <LoadingRows />
      ) : requests.isError ? (
        <ErrorBox error={requests.error} onRetry={() => void requests.refetch()} />
      ) : requests.data.items.length === 0 ? (
        <EmptyState icon={<Inbox className="size-6" />} title={t("noRequests")} />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {requests.data.items.map((r) => (
            <RequestCard key={r.id} request={r} />
          ))}
        </div>
      )}
    </>
  );
}

function RequestCard({ request }: { request: AccessRequest }) {
  const t = useTranslations("admin");
  const tc = useTranslations("common");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const queryClient = useQueryClient();
  const noteId = useId();
  const [rejecting, setRejecting] = useState(false);
  const [note, setNote] = useState("");
  const [invite, setInvite] = useState<CreatedInvite | null>(null);
  const done = () => void queryClient.invalidateQueries({ queryKey: ["admin", "requests"] });
  const approve = useMutation({
    mutationFn: () => api<{ invite: CreatedInvite }>(`admin/requests/${seg(request.id)}/approve`, { method: "POST" }),
    onSuccess: (data) => setInvite(data.invite),
  });
  const reject = useMutation({
    mutationFn: () => api<AccessRequest>(`admin/requests/${seg(request.id)}/reject`, { method: "POST", body: { note: note.trim() || null } }),
    onSuccess: done,
  });

  return (
    <Card data-testid="request-card">
      <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="font-semibold">{request.name}</h2>
        <span className="text-xs text-slate-500">{formatDateTime(request.created_at, locale, timeZone)}</span>
      </div>
      <p className="break-all text-sm text-slate-700 dark:text-slate-300">{request.email}</p>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        {request.telegram_username ? `@${request.telegram_username} · ` : ""}
        {request.language.toUpperCase()}
      </p>
      {request.has_account && <p className="mt-1 text-xs font-medium text-amber-700 dark:text-amber-300">{t("hasAccount")}</p>}
      <p className="mt-2 whitespace-pre-wrap break-words text-sm">{request.reason}</p>

      {invite ? (
        <div className="mt-3 space-y-2" aria-live="polite">
          <p className="text-sm font-medium text-emerald-700 dark:text-emerald-300">{t("approvedShare")}</p>
          <LinkActions link={invite.link} code={invite.code} />
          <Button size="sm" variant="ghost" onClick={done}>
            {tc("close")}
          </Button>
        </div>
      ) : request.status !== "pending" ? (
        <p className="mt-3 text-sm text-slate-600 dark:text-slate-400">
          {t(`request_${request.status}`)}
          {request.decision_note ? `: ${request.decision_note}` : ""}
        </p>
      ) : rejecting ? (
        <div className="mt-3 space-y-2">
          <Field id={noteId} label={t("rejectNote")}>
            <Input id={noteId} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <div className="flex gap-2">
            <Button size="sm" variant="danger" loading={reject.isPending} onClick={() => reject.mutate()}>
              {t("reject")}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>
              {tc("cancel")}
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button size="sm" loading={approve.isPending} onClick={() => approve.mutate()}>
            {t("approve")}
          </Button>
          <Button size="sm" variant="secondary" onClick={() => setRejecting(true)}>
            {t("reject")}
          </Button>
        </div>
      )}
      {(approve.isError || reject.isError) && <div className="mt-2"><ErrorBox error={approve.error ?? reject.error} /></div>}
    </Card>
  );
}
