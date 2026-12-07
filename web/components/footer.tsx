import Link from "next/link";
import { getTranslations } from "next-intl/server";

export async function Footer() {
  const t = await getTranslations("common");
  const tl = await getTranslations("legal");
  const link = "underline underline-offset-2 hover:text-slate-900 dark:hover:text-white";
  const year = new Date().getUTCFullYear();
  return (
    <footer className="mt-12 border-t border-slate-200 bg-white/60 dark:border-slate-800 dark:bg-slate-900/40">
      <div className="mx-auto flex max-w-6xl flex-col gap-2 px-4 py-6 text-sm text-slate-600 sm:flex-row sm:items-center sm:justify-between dark:text-slate-400">
        <p className="font-medium text-slate-700 dark:text-slate-300">{t("disclaimer")}</p>
        <p>
          {t("watchOnly")} · {t("chartBy")}{" "}
          <a
            className="underline underline-offset-2 hover:text-slate-900 dark:hover:text-white"
            href="https://www.tradingview.com/"
            target="_blank"
            rel="noopener noreferrer"
          >
            TradingView
          </a>{" "}
          · © {year} {t("appName")}
        </p>
        <nav aria-label={tl("privacy")} className="flex gap-4">
          <Link className={link} href="/privacy">
            {tl("privacy")}
          </Link>
          <Link className={link} href="/terms">
            {tl("terms")}
          </Link>
        </nav>
      </div>
    </footer>
  );
}
