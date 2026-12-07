import { ShieldCheck } from "lucide-react";
import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { LanguageSwitcher } from "./language-switcher";
import { ThemeToggle } from "./theme-toggle";

export async function PublicHeader({ loggedIn }: { loggedIn: boolean }) {
  const t = await getTranslations();
  return (
    <header className="border-b border-slate-200 bg-white/80 dark:border-slate-800 dark:bg-slate-950/80">
      <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4">
        <Link href="/" className="flex items-center gap-2 font-semibold text-slate-900 dark:text-white">
          <ShieldCheck className="size-6 text-brand-600" aria-hidden />
          <span className="hidden sm:inline">{t("common.appName")}</span>
          <span className="sm:hidden">GIS</span>
        </Link>
        <div className="ml-auto flex items-center gap-2">
          <LanguageSwitcher loggedIn={loggedIn} />
          <ThemeToggle />
          {loggedIn ? (
            <Link href="/dashboard" className="hidden rounded-md px-3 py-2 text-sm font-medium text-brand-700 hover:bg-brand-50 sm:inline dark:text-brand-100 dark:hover:bg-slate-800">
              {t("nav.dashboard")}
            </Link>
          ) : (
            <Link href="/login" className="hidden rounded-md px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 sm:inline dark:text-slate-200 dark:hover:bg-slate-800">
              {t("nav.login")}
            </Link>
          )}
        </div>
      </div>
    </header>
  );
}
