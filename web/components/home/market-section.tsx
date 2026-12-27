import { Lock } from "lucide-react";
import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { MarketOverview } from "@/components/market-overview";
import { NewsCard, TopMovers } from "@/components/market-pulse";
import { buttonClass } from "@/lib/classes";

const INDICES = ["S&P 500", "Nasdaq-100", "Dow Jones"];

/**
 * Market data needs a login, here as everywhere else. A visitor sees which markets are covered and
 * no numbers: nothing on this page may look like a price when it isn't one.
 */
export async function MarketSection({ loggedIn }: { loggedIn: boolean }) {
  const t = await getTranslations("home");
  const tl = await getTranslations("landing");
  return (
    <section aria-labelledby="home-market" className="mx-auto max-w-shell px-4 py-16 sm:px-6">
      <div className="reveal mb-6 max-w-2xl">
        <h2 id="home-market" className="font-display text-3xl font-semibold tracking-tight sm:text-4xl">
          {t("marketTitle")}
        </h2>
        <p className="mt-2 text-slate-700 dark:text-slate-300">{t("marketText")}</p>
      </div>
      {loggedIn ? (
        <div className="grid gap-5 lg:grid-cols-3">
          <MarketOverview className="lg:col-span-3" />
          <TopMovers />
          <NewsCard className="lg:col-span-2" limit={5} />
        </div>
      ) : (
        <div className="panel reveal grid sm:grid-cols-3">
          {INDICES.map((name) => (
            <p key={name} className="border-(--panel-line) px-5 py-6 font-display not-first:border-t sm:not-first:border-t-0 sm:not-first:border-l text-2xl font-medium">
              {name}
            </p>
          ))}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-(--panel-line) px-5 py-4 sm:col-span-3">
            <p className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
              <Lock className="size-4 shrink-0" aria-hidden />
              {t("marketLocked")}
            </p>
            <Link href="/login" className={buttonClass("secondary", "sm")}>
              {tl("ctaLogin")}
            </Link>
          </div>
        </div>
      )}
    </section>
  );
}
