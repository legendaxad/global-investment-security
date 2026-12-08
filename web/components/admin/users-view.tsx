"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState } from "react";

import { Button, Card, EmptyState, ErrorBox, Input, LoadingRows, PageTitle, cx } from "@/components/ui";
import { api, seg } from "@/lib/api";
import type { AdminUser, AdminUsersPage } from "@/lib/admin";
import { formatDateTime } from "@/lib/format";
import { useDebounced, useTimeZone } from "@/lib/hooks";

import { ConfirmButton, useAdminQuery } from "./admin-shell";

const LIMIT = 25;

export function UsersView() {
  const t = useTranslations("admin");
  const searchId = useId();
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const query = useDebounced(q.trim(), 300);
  const users = useAdminQuery<AdminUsersPage>(["admin", "users"], "admin/users", { q: query, page, limit: LIMIT });
  const pages = users.data ? Math.max(1, Math.ceil(users.data.total / LIMIT)) : 1;

  return (
    <>
      <PageTitle>{t("usersTitle")}</PageTitle>
      <label htmlFor={searchId} className="sr-only">{t("searchEmail")}</label>
      <Input
        id={searchId}
        type="search"
        value={q}
        placeholder={t("searchEmail")}
        onChange={(e) => { setQ(e.target.value); setPage(1); }}
        className="mb-3 max-w-md"
      />
      {users.isPending ? (
        <LoadingRows />
      ) : users.isError ? (
        <ErrorBox error={users.error} onRetry={() => void users.refetch()} />
      ) : users.data.items.length === 0 ? (
        <EmptyState icon={<Users className="size-6" />} title={t("noUsers")} />
      ) : (
        <>
          <p className="mb-2 text-sm text-slate-600 dark:text-slate-400">{t("userCount", { count: users.data.total })}</p>
          <ul className="grid gap-3 md:grid-cols-2">
            {users.data.items.map((u) => (
              <UserCard key={u.id} user={u} />
            ))}
          </ul>
          {pages > 1 && (
            <nav aria-label={t("pagination")} className="mt-4 flex items-center justify-center gap-3">
              <Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
                {t("previous")}
              </Button>
              <span className="tabular text-sm">{t("pageOf", { page, pages })}</span>
              <Button size="sm" variant="secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>
                {t("next")}
              </Button>
            </nav>
          )}
        </>
      )}
    </>
  );
}

function Flag({ on, label }: { on: boolean; label: string }) {
  return (
    <span
      className={cx(
        "rounded-full px-2 py-0.5 text-xs font-medium",
        on ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200" : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400",
      )}
    >
      {label}
    </span>
  );
}

function UserCard({ user }: { user: AdminUser }) {
  const t = useTranslations("admin");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const queryClient = useQueryClient();
  const [done, setDone] = useState<string | null>(null);
  const action = useMutation({
    mutationFn: (what: "disable" | "enable" | "revoke-sessions") =>
      api<AdminUser | { revoked: number }>(`admin/users/${seg(user.id)}/${what}`, { method: "POST" }),
    onSuccess: (data) => {
      if ("revoked" in data) setDone(t("sessionsRevoked", { count: data.revoked }));
      void queryClient.invalidateQueries({ queryKey: ["admin", "users"] });
    },
  });
  const self = user.role === "superadmin";
  return (
    <li>
      <Card className={cx(!user.is_active && "opacity-75")} data-testid="user-card">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="break-all font-semibold">{user.email}</h2>
          {self && <span className="text-xs font-semibold uppercase text-brand-700 dark:text-brand-100">{t("superadmin")}</span>}
        </div>
        <p className="text-sm text-slate-600 dark:text-slate-400">{user.display_name}</p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          <Flag on={user.is_active} label={user.is_active ? t("active") : t("disabled")} />
          <Flag on={user.is_2fa_enabled} label={user.is_2fa_enabled ? t("twofaOn") : t("twofaOff")} />
          <Flag on={user.telegram_linked} label={user.telegram_linked ? t("telegramYes") : t("telegramNo")} />
        </div>
        <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
          {t("created", { date: formatDateTime(user.created_at, locale, timeZone) })} ·{" "}
          {t("lastLogin", { date: user.last_login_at ? formatDateTime(user.last_login_at, locale, timeZone) : "—" })}
        </p>
        {done && <p className="mt-2 text-sm text-emerald-700 dark:text-emerald-300" role="status">{done}</p>}
        {action.isError && <div className="mt-2"><ErrorBox error={action.error} /></div>}
        {!self && (
          <div className="mt-3 flex flex-wrap gap-2">
            {user.is_active ? (
              <ConfirmButton label={t("disable")} confirmLabel={t("disableConfirm")} onConfirm={() => action.mutate("disable")} pending={action.isPending} />
            ) : (
              <Button size="sm" variant="secondary" loading={action.isPending} onClick={() => action.mutate("enable")}>
                {t("enable")}
              </Button>
            )}
            <ConfirmButton
              label={t("revokeSessions")}
              confirmLabel={t("revokeSessionsConfirm")}
              variant="secondary"
              onConfirm={() => action.mutate("revoke-sessions")}
              pending={action.isPending}
            />
          </div>
        )}
      </Card>
    </li>
  );
}
