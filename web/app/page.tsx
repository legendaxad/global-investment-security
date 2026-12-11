import { BarChart3, Bell, Eye, KeyRound, Lock, ShieldCheck, ShieldOff, TrendingUp } from "lucide-react";
import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { PublicHeader } from "@/components/public-header";
import { registrationMode } from "@/lib/server/registration";
import { hasSessionCookie } from "@/lib/server/session";

export default async function LandingPage() {
  const t = await getTranslations("landing");
  const loggedIn = await hasSessionCookie();
  // Open sign-up needs no invite, so "request access" is only offered otherwise.
  const offerAccessRequest = !loggedIn && (await registrationMode()) !== "open";
  const features = [
    { Icon: TrendingUp, title: t("f1Title"), text: t("f1Text") },
    { Icon: BarChart3, title: t("f2Title"), text: t("f2Text") },
    { Icon: Bell, title: t("f3Title"), text: t("f3Text") },
  ];
  const security = [
    { Icon: KeyRound, title: t("s1Title"), text: t("s1Text") },
    { Icon: Lock, title: t("s2Title"), text: t("s2Text") },
    { Icon: ShieldCheck, title: t("s3Title"), text: t("s3Text") },
    { Icon: ShieldOff, title: t("s4Title"), text: t("s4Text") },
  ];
  return (
    <>
      <PublicHeader loggedIn={loggedIn} />
      <main id="main" className="flex-1">
        <section className="mx-auto max-w-6xl px-4 pb-12 pt-12 sm:pt-20">
          <p className="inline-flex items-center gap-2 rounded-full bg-brand-50 px-3 py-1 text-sm font-medium text-brand-700 dark:bg-slate-800 dark:text-brand-100">
            <Eye className="size-4" aria-hidden />
            {t("eyebrow")}
          </p>
          <h1 className="mt-4 max-w-3xl text-3xl font-bold tracking-tight text-slate-900 sm:text-5xl dark:text-white">
            {t("title")}
          </h1>
          <p className="mt-4 max-w-2xl text-lg text-slate-600 dark:text-slate-300">{t("subtitle")}</p>
          <div className="mt-8 flex flex-wrap gap-3">
            {loggedIn ? (
              <Link href="/dashboard" className="inline-flex min-h-11 items-center rounded-lg bg-brand-600 px-5 font-medium text-white hover:bg-brand-700">
                {t("ctaDashboard")}
              </Link>
            ) : (
              <>
                <Link href="/register" className="inline-flex min-h-11 items-center rounded-lg bg-brand-600 px-5 font-medium text-white hover:bg-brand-700">
                  {t("ctaRegister")}
                </Link>
                <Link
                  href="/login"
                  className="inline-flex min-h-11 items-center rounded-lg border border-slate-300 bg-white px-5 font-medium text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:hover:bg-slate-800"
                >
                  {t("ctaLogin")}
                </Link>
                {offerAccessRequest && (
                  <Link href="/request-access" className="inline-flex min-h-11 items-center px-2 font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
                    {t("ctaRequestAccess")}
                  </Link>
                )}
              </>
            )}
          </div>
        </section>

        <section aria-labelledby="principle" className="mx-auto max-w-6xl px-4">
          <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5 sm:p-6 dark:border-amber-900 dark:bg-amber-950/30">
            <h2 id="principle" className="text-lg font-semibold text-amber-950 dark:text-amber-100">
              {t("principleTitle")}
            </h2>
            <p className="mt-2 text-amber-900 dark:text-amber-200">{t("principleText")}</p>
          </div>
        </section>

        <section aria-labelledby="features" className="mx-auto max-w-6xl px-4 py-12">
          <h2 id="features" className="text-xl font-semibold text-slate-900 dark:text-white">
            {t("featuresTitle")}
          </h2>
          <ul className="mt-5 grid gap-4 sm:grid-cols-3">
            {features.map(({ Icon, title, text }) => (
              <li key={title} className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <Icon className="size-6 text-brand-600" aria-hidden />
                <h3 className="mt-3 font-semibold text-slate-900 dark:text-white">{title}</h3>
                <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{text}</p>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="security" className="mx-auto max-w-6xl px-4">
          <h2 id="security" className="text-xl font-semibold text-slate-900 dark:text-white">
            {t("securityTitle")}
          </h2>
          <ul className="mt-5 grid gap-4 sm:grid-cols-2">
            {security.map(({ Icon, title, text }) => (
              <li key={title} className="flex gap-4 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900">
                <Icon className="size-6 shrink-0 text-emerald-600" aria-hidden />
                <div>
                  <h3 className="font-semibold text-slate-900 dark:text-white">{title}</h3>
                  <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{text}</p>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </main>
    </>
  );
}
