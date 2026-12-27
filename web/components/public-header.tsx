import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { BarShell } from "./bar-shell";
import { LanguageSwitcher } from "./language-switcher";
import { LogoMark, LogoText } from "./logo";
import { ThemeToggle } from "./theme-toggle";
import { buttonClass } from "@/lib/classes";

export async function PublicHeader({ loggedIn }: { loggedIn: boolean }) {
  const t = await getTranslations();
  return (
    <BarShell>
      <Link href="/" className="flex items-center gap-2.5 text-slate-900 dark:text-white">
        <LogoMark className="size-7" />
        <LogoText className="hidden md:inline">{t("common.appName")}</LogoText>
        <LogoText className="text-lg md:hidden">GIS</LogoText>
      </Link>
      <div className="ml-auto flex items-center gap-2">
        <LanguageSwitcher loggedIn={loggedIn} />
        <ThemeToggle />
        <Link href={loggedIn ? "/dashboard" : "/login"} className={`${buttonClass("secondary", "sm")} hidden! sm:inline-flex!`}>
          {loggedIn ? t("nav.dashboard") : t("nav.login")}
        </Link>
      </div>
    </BarShell>
  );
}
