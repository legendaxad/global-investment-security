"use client";

import { BellRing } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { alertText } from "@/lib/alert-text";
import { formatDateTime } from "@/lib/format";
import type { Notification } from "@/lib/types";

import { cx } from "./ui";

/** One notification: alert text rendered from `data` in the user's language (else `message`). */
export function NotificationItem({ n, timeZone, action }: { n: Notification; timeZone: string; action?: ReactNode }) {
  const t = useTranslations("notifications");
  const ta = useTranslations("alertText");
  const locale = useLocale();
  const expired = n.status === "expired";
  const unread = !n.read_at && !expired;
  const text = alertText(n, (key, values) => ta(key as never, values as never), locale);
  return (
    <li
      className={cx(
        "flex gap-3 py-3",
        expired && "opacity-60",
      )}
      data-status={n.status}
    >
      <BellRing className={cx("mt-0.5 size-5 shrink-0", unread ? "text-brand-600" : "text-slate-400")} aria-hidden />
      <div className="min-w-0 flex-1">
        <p className={cx("text-sm", unread ? "font-medium text-slate-900 dark:text-white" : "text-slate-700 dark:text-slate-300", expired && "line-through decoration-slate-400")}>
          {unread && <span className="sr-only">{t("unread")}: </span>}
          {text}
        </p>
        <p className="mt-1 flex flex-wrap gap-x-2 text-xs text-slate-500 dark:text-slate-400">
          <time dateTime={n.created_at}>{formatDateTime(n.created_at, locale, timeZone)}</time>
          <span aria-hidden>·</span>
          <span>{t(`channel.${n.channel}` as never)}</span>
          <span aria-hidden>·</span>
          <span className={cx(expired && "font-medium", n.status === "failed" && "text-red-700 dark:text-red-400")}>
            {t(`status.${n.status}` as never)}
          </span>
        </p>
      </div>
      {action}
    </li>
  );
}
