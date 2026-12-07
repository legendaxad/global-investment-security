"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Globe } from "lucide-react";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useId, useTransition } from "react";

import { api, request } from "@/lib/api";
import { meKey } from "@/lib/hooks";
import { LOCALE_NAMES, LOCALES, type Locale } from "@/lib/locales";
import type { User } from "@/lib/types";

/** Logged in: saves the language to the profile (the BFF updates the cookie). Logged out: cookie only. */
export function LanguageSwitcher({ loggedIn }: { loggedIn: boolean }) {
  const t = useTranslations("nav");
  const locale = useLocale();
  const router = useRouter();
  const queryClient = useQueryClient();
  const [pending, startTransition] = useTransition();
  const id = useId();

  async function change(next: Locale) {
    try {
      if (loggedIn) {
        const user = await api<User>("users/me", { method: "PATCH", body: { language: next } });
        queryClient.setQueryData(meKey, user);
      } else {
        await request("/api/locale", { method: "POST", body: { locale: next } });
      }
    } finally {
      startTransition(() => router.refresh());
    }
  }

  return (
    <div className="flex items-center gap-1.5">
      <Globe className="size-4 text-slate-500" aria-hidden />
      <label htmlFor={id} className="sr-only">
        {t("language")}
      </label>
      <select
        id={id}
        value={locale}
        disabled={pending}
        onChange={(e) => void change(e.target.value as Locale)}
        className="min-h-9 rounded-md border border-slate-300 bg-white px-2 text-sm dark:border-slate-700 dark:bg-slate-900"
      >
        {LOCALES.map((l) => (
          <option key={l} value={l} lang={l}>
            {LOCALE_NAMES[l]}
          </option>
        ))}
      </select>
    </div>
  );
}
