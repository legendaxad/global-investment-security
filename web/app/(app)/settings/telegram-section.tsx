"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Send } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { QrImage } from "@/components/qr";
import { Button, ErrorBox, Notice } from "@/components/ui";
import { api } from "@/lib/api";
import { meKey, useCountdown } from "@/lib/hooks";
import type { LinkCode, User } from "@/lib/types";

function mmss(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

/** Only links to Telegram itself are shown as a button / QR. */
function safeDeepLink(link: string | null): string | null {
  return link && /^https:\/\/t\.me\/[A-Za-z0-9_]{5,64}\?start=[A-Za-z0-9]{4,32}$/.test(link) ? link : null;
}

/** Opt in/out of /broadcast announcements (the bot's /notify_off and /notify_on do the same). */
export function AnnouncementsToggle({ user }: { user: User }) {
  const t = useTranslations("settings");
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (enabled: boolean) => api<User>("users/me", { method: "PATCH", body: { announcements_enabled: enabled } }),
    onSuccess: (me) => queryClient.setQueryData(meKey, me),
  });
  const checked = save.isPending ? Boolean(save.variables) : user.announcements_enabled !== false;
  return (
    <div className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-800">
      <p className="text-sm font-medium text-slate-900 dark:text-white">{t("announcementsTitle")}</p>
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("announcementsText")}</p>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          className="size-4"
          checked={checked}
          disabled={save.isPending}
          onChange={(e) => save.mutate(e.target.checked)}
          data-testid="announcements-toggle"
        />
        {t("announcementsOn")}
      </label>
      {save.isSuccess && <p className="text-xs text-slate-500" role="status">{t("announcementsSaved")}</p>}
      {save.isError && <ErrorBox error={save.error} />}
    </div>
  );
}

/** Telegram reminders the evening before a watchlist stock reports earnings. */
export function EarningsRemindersToggle({ user }: { user: User }) {
  const t = useTranslations("settings");
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (enabled: boolean) => api<User>("users/me", { method: "PATCH", body: { earnings_reminders: enabled } }),
    onSuccess: (me) => queryClient.setQueryData(meKey, me),
  });
  const checked = save.isPending ? Boolean(save.variables) : user.earnings_reminders !== false;
  return (
    <div className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-800">
      <p className="text-sm font-medium text-slate-900 dark:text-white">{t("earningsTitle")}</p>
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("earningsText")}</p>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          className="size-4"
          checked={checked}
          disabled={save.isPending}
          onChange={(e) => save.mutate(e.target.checked)}
          data-testid="earnings-toggle"
        />
        {t("earningsOn")}
      </label>
      {save.isSuccess && <p className="text-xs text-slate-500" role="status">{t("announcementsSaved")}</p>}
      {save.isError && <ErrorBox error={save.error} />}
    </div>
  );
}

/** Telegram reminders the evening before a held or watched stock goes ex-dividend (off by default). */
export function DividendRemindersToggle({ user }: { user: User }) {
  const t = useTranslations("settings");
  const queryClient = useQueryClient();
  const save = useMutation({
    mutationFn: (enabled: boolean) => api<User>("users/me", { method: "PATCH", body: { dividend_reminders: enabled } }),
    onSuccess: (me) => queryClient.setQueryData(meKey, me),
  });
  const checked = save.isPending ? Boolean(save.variables) : user.dividend_reminders === true;
  return (
    <div className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-800">
      <p className="text-sm font-medium text-slate-900 dark:text-white">{t("dividendsTitle")}</p>
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("dividendsText")}</p>
      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          className="size-4"
          checked={checked}
          disabled={save.isPending}
          onChange={(e) => save.mutate(e.target.checked)}
          data-testid="dividend-toggle"
        />
        {t("dividendsOn")}
      </label>
      {save.isSuccess && <p className="text-xs text-slate-500" role="status">{t("announcementsSaved")}</p>}
      {save.isError && <ErrorBox error={save.error} />}
    </div>
  );
}

export function TelegramSection({ user }: { user: User }) {
  const t = useTranslations("settings");
  const queryClient = useQueryClient();
  const [link, setLink] = useState<{ code: LinkCode; deadline: number } | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const secondsLeft = useCountdown(link?.deadline ?? null);
  const waiting = link !== null && secondsLeft > 0 && !user.telegram_linked;

  // While a code is open, check every few seconds whether the bot linked the account.
  useQuery({
    queryKey: ["me", "telegram-poll"],
    queryFn: async () => {
      const me = await api<User>("users/me");
      queryClient.setQueryData(meKey, me);
      if (me.telegram_linked) setLink(null); // linked: the code is used up
      return me;
    },
    enabled: waiting,
    refetchInterval: 4000,
  });

  const create = useMutation({
    mutationFn: () => api<LinkCode>("auth/telegram/link-code", { method: "POST" }),
    onSuccess: (code) => {
      setMessage(null);
      setLink({ code, deadline: Date.now() + code.expires_in * 1000 });
    },
  });
  const unlink = useMutation({
    mutationFn: () => api("auth/telegram", { method: "DELETE" }),
    onSuccess: () => {
      setLink(null);
      setMessage(t("unlinked"));
      void queryClient.invalidateQueries({ queryKey: meKey });
    },
  });

  if (user.telegram_linked) {
    return (
      <div className="space-y-3">
        <p className="flex items-center gap-2 text-sm font-medium text-emerald-700 dark:text-emerald-300" data-testid="telegram-status">
          <CheckCircle2 className="size-5" aria-hidden />
          {t("linked")}
        </p>
        {unlink.isError && <ErrorBox error={unlink.error} />}
        <Button
          variant="danger"
          loading={unlink.isPending}
          onClick={() => {
            if (window.confirm(t("unlinkConfirm"))) unlink.mutate();
          }}
        >
          {t("unlink")}
        </Button>
        <AnnouncementsToggle user={user} />
        <EarningsRemindersToggle user={user} />
        <DividendRemindersToggle user={user} />
      </div>
    );
  }

  const deepLink = safeDeepLink(link?.code.deep_link ?? null);
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-600 dark:text-slate-400" data-testid="telegram-status">
        {t("notLinked")} {t("telegramIntro")}
      </p>
      {message && <Notice kind="success">{message}</Notice>}
      {create.isError && <ErrorBox error={create.error} />}
      {link && secondsLeft > 0 ? (
        <div className="space-y-4">
          {deepLink && (
            <>
              <a
                href={deepLink}
                target="_blank"
                rel="noopener noreferrer"
                data-testid="telegram-deep-link"
                className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-sky-600 px-4 font-medium text-white hover:bg-sky-700"
              >
                <Send className="size-4" aria-hidden />
                {t("openTelegram")}
              </a>
              <div>
                <p className="mb-2 text-sm text-slate-600 dark:text-slate-400">{t("scanTelegram")}</p>
                <QrImage text={deepLink} alt={t("telegramQrAlt")} size={176} />
              </div>
            </>
          )}
          <div>
            <p className="text-sm text-slate-600 dark:text-slate-400">{t("sendCode")}</p>
            <code data-testid="telegram-code" className="mt-1 inline-block rounded-md bg-slate-100 px-3 py-1.5 font-mono text-lg tracking-widest select-all dark:bg-slate-800">
              /link {link.code.code}
            </code>
          </div>
          <p className="tabular text-sm text-slate-600 dark:text-slate-400" aria-live="off">
            {t("expiresIn", { time: mmss(secondsLeft) })}
          </p>
          <p className="text-sm text-slate-500" role="status">
            {t("waiting")}
          </p>
        </div>
      ) : (
        <>
          {link && <p className="text-sm text-amber-700 dark:text-amber-300">{t("codeExpired")}</p>}
          <Button onClick={() => create.mutate()} loading={create.isPending}>
            <Send className="size-4" aria-hidden />
            {create.isPending ? t("gettingCode") : link ? t("newCode") : t("getCode")}
          </Button>
        </>
      )}
    </div>
  );
}
