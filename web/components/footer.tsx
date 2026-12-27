import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { LogoMark, LogoText } from "./logo";

const EXPLORE = [
  ["/search", "search"],
  ["/assistant", "assistant"],
  ["/compare", "compare"],
  ["/dividends", "dividends"],
  ["/watchlists", "watchlists"],
  ["/community", "community"],
] as const;

export async function Footer() {
  const t = await getTranslations("common");
  const tn = await getTranslations("nav");
  const tl = await getTranslations("legal");
  const tf = await getTranslations("footer");
  const link = "inline-flex min-h-8 items-center transition-colors hover:text-brand-700 dark:hover:text-white";
  const year = new Date().getUTCFullYear();
  return (
    <footer className="mt-16 border-t border-(--panel-line) bg-slate-500/5 text-sm text-slate-700 dark:text-slate-300">
      <div className="mx-auto max-w-shell px-4 py-10 sm:px-6">
        <div className="grid gap-8 sm:grid-cols-2 lg:grid-cols-12">
          <div className="lg:col-span-6">
            <p className="flex items-center gap-2.5 text-slate-900 dark:text-white">
              <LogoMark className="size-8" />
              <LogoText>{t("appName")}</LogoText>
            </p>
            <p className="mt-4 max-w-md font-medium">{t("disclaimer")}</p>
            <p className="mt-1 max-w-md">{t("watchOnly")}</p>
          </div>
          <nav aria-label={tf("explore")} className="lg:col-span-4">
            <p className="font-semibold text-slate-900 dark:text-white">{tf("explore")}</p>
            <ul className="mt-2 grid grid-cols-2 gap-x-6">
              {EXPLORE.map(([href, key]) => (
                <li key={href}>
                  <Link className={link} href={href}>
                    {tn(key)}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
          <nav aria-label={tf("legal")} className="lg:col-span-2">
            <p className="font-semibold text-slate-900 dark:text-white">{tf("legal")}</p>
            <ul className="mt-2">
              <li>
                <Link className={link} href="/privacy">
                  {tl("privacy")}
                </Link>
              </li>
              <li>
                <Link className={link} href="/terms">
                  {tl("terms")}
                </Link>
              </li>
            </ul>
          </nav>
        </div>
        <p className="mt-8 border-t border-(--panel-line) pt-5 text-slate-600 dark:text-slate-400">
          © {year} {t("appName")} · {t("chartBy")}{" "}
          <a className="underline underline-offset-2 hover:text-slate-900 dark:hover:text-white" href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer">
            TradingView
          </a>
        </p>
      </div>
    </footer>
  );
}
