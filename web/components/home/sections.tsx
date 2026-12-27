import { ArrowRight, ArrowUpRight, Bell, ChartCandlestick, ChartLine, Coins, KeyRound, List, Lock, ShieldCheck, ShieldOff, UsersRound } from "lucide-react";
import Link from "next/link";
import { getTranslations } from "next-intl/server";
import type { ReactNode } from "react";

import { SimulationBanner } from "@/components/simulation-banner";
import { buttonClass, cx } from "@/lib/classes";

import { ChartDemo } from "./chart-demo";

const wrap = "mx-auto max-w-shell px-4 py-16 sm:px-6 lg:py-24";

function Heading({ id, children }: { id: string; children: ReactNode }) {
  return (
    <h2 id={id} className="font-display text-3xl font-semibold tracking-tight text-balance text-slate-900 sm:text-4xl dark:text-white">
      {children}
    </h2>
  );
}

export async function Capabilities() {
  const t = await getTranslations("home");
  const tn = await getTranslations("nav");
  const tl = await getTranslations("landing");
  const items = [
    { Icon: ChartCandlestick, href: "/search", title: tl("f2Title"), text: t("capCharts"), wide: true },
    { Icon: Bell, href: "/alerts", title: tl("f3Title"), text: tl("f3Text"), wide: false },
    { Icon: List, href: "/watchlists", title: tn("watchlists"), text: t("capWatchlists"), wide: false },
    { Icon: Coins, href: "/dividends", title: tn("dividends"), text: t("capDividends"), wide: false },
    { Icon: ChartLine, href: "/compare", title: tn("compare"), text: t("capCompare"), wide: false },
    { Icon: UsersRound, href: "/community", title: tn("community"), text: t("capCommunity"), wide: true },
  ];
  return (
    <section aria-labelledby="features" className={wrap}>
      <div className="reveal max-w-2xl">
        <Heading id="features">{t("capTitle")}</Heading>
      </div>
      <ul className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {items.map(({ Icon, href, title, text, wide }) => (
          <li key={href} className={cx("reveal", wide && "lg:col-span-2")}>
            <Link href={href} className="panel group flex h-full min-h-48 flex-col p-5 transition-transform duration-300 ease-mech hover:-translate-y-1">
              <span className="flex items-start justify-between">
                <Icon className="size-7 text-brand-600 dark:text-brand-300" strokeWidth={1.5} aria-hidden />
                <ArrowUpRight className="size-5 text-slate-600 dark:text-slate-400 transition-transform duration-300 ease-mech group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-brand-500" aria-hidden />
              </span>
              <h3 className="mt-auto pt-8 text-lg font-semibold text-slate-900 dark:text-white">{title}</h3>
              <p className="mt-1 max-w-prose text-sm text-slate-700 dark:text-slate-300">{text}</p>
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

export async function ChartSection() {
  const t = await getTranslations("home");
  return (
    <section aria-labelledby="home-chart" className={cx(wrap, "grid items-center gap-8 lg:grid-cols-12")}>
      <div className="reveal lg:col-span-4">
        <Heading id="home-chart">{t("chartTitle")}</Heading>
        <p className="mt-3 text-slate-700 dark:text-slate-300">{t("chartText")}</p>
      </div>
      <div className="reveal min-w-0 lg:col-span-8">
        <ChartDemo />
      </div>
    </section>
  );
}

export async function SimulatorSection() {
  const t = await getTranslations("home");
  const facts = [
    ["$100,000", t("simCash")],
    [t("simDelayValue"), t("simDelay")],
    ["0.1%", t("simFee")],
    ["$0", t("simReal")],
  ] as const;
  return (
    <section aria-labelledby="home-sim" className="border-y border-(--panel-line) bg-slate-500/5">
      <div className={wrap}>
        <div className="grid gap-6 lg:grid-cols-12 lg:items-end">
          <div className="reveal lg:col-span-7">
            <Heading id="home-sim">{t("simTitle")}</Heading>
            <p className="mt-3 max-w-2xl text-slate-700 dark:text-slate-300">{t("simText")}</p>
          </div>
          <SimulationBanner className="reveal lg:col-span-5" />
        </div>
        <dl className="mt-10 grid gap-x-6 gap-y-8 sm:grid-cols-2 lg:grid-cols-[1.5fr_1fr_1fr_1fr]">
          {facts.map(([value, label]) => (
            <div key={label} className="reveal flex flex-col-reverse justify-end border-t-2 border-brand-500 pt-4">
              <dt className="mt-1 text-sm text-slate-700 dark:text-slate-300">{label}</dt>
              <dd className="font-display text-4xl font-semibold text-slate-900 sm:text-5xl dark:text-white">{value}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

const PROMPTS = ["trend", "risks", "dividend"] as const;

export async function AssistantSection() {
  const t = await getTranslations("home");
  const ta = await getTranslations("assistant");
  return (
    <section aria-labelledby="home-ai" className={cx(wrap, "grid gap-10 lg:grid-cols-2 lg:items-center")}>
      <div className="reveal">
        <Heading id="home-ai">{t("aiTitle")}</Heading>
        <p className="mt-3 max-w-xl text-slate-700 dark:text-slate-300">{ta("subtitle")}</p>
        <p className="mt-4 max-w-xl text-sm text-slate-600 dark:text-slate-400">{ta("disclaimer")}</p>
      </div>
      <ul className="space-y-3">
        {PROMPTS.map((key, i) => {
          const prompt = ta(`suggestions.${key}`);
          return (
            <li key={key} className={cx("reveal", ["lg:mr-16", "lg:ml-16", "lg:ml-6 lg:mr-10"][i])}>
              <Link
                href={`/assistant?ask=${encodeURIComponent(prompt)}`}
                className="panel group flex items-center gap-4 p-4 transition-transform duration-300 ease-mech hover:-translate-y-0.5 sm:p-5"
              >
                <span className="flex-1 text-slate-900 dark:text-white">{prompt}</span>
                <ArrowRight className="size-5 shrink-0 text-brand-600 transition-transform duration-300 ease-mech group-hover:translate-x-1 dark:text-brand-300" aria-hidden />
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export async function SecuritySection() {
  const t = await getTranslations("home");
  const tl = await getTranslations("landing");
  const nodes = [
    [t("nodeBrowser"), t("nodeBrowserText")],
    [t("nodeServer"), t("nodeServerText")],
    [t("nodeData"), t("nodeDataText")],
  ] as const;
  const facts = [
    { Icon: KeyRound, title: tl("s1Title"), text: tl("s1Text") },
    { Icon: Lock, title: tl("s2Title"), text: tl("s2Text") },
    { Icon: ShieldCheck, title: tl("s3Title"), text: tl("s3Text") },
    { Icon: ShieldOff, title: tl("s4Title"), text: tl("s4Text") },
  ];
  return (
    <section aria-labelledby="security" className={wrap}>
      <div className="reveal max-w-2xl">
        <Heading id="security">{tl("securityTitle")}</Heading>
        <p className="mt-3 text-slate-700 dark:text-slate-300">{t("secIntro")}</p>
      </div>
      {/* The path of one request, left to right (top to bottom on a phone). */}
      <ol className="mt-10 grid lg:grid-cols-3">
        {nodes.map(([title, text], i) => (
          <li key={title} className="reveal relative pb-8 pl-10 lg:pr-10 lg:pb-0 lg:pl-0">
            {i < nodes.length - 1 && (
              <span aria-hidden className="absolute top-3 bottom-0 left-[11px] w-px overflow-hidden bg-slate-500/40 lg:top-[11px] lg:right-0 lg:bottom-auto lg:left-6 lg:h-px lg:w-auto">
                <span className="hidden h-full w-1/4 bg-ion lg:block" style={{ animation: `beam 3.2s ease-in-out ${i * 1.1}s infinite` }} />
              </span>
            )}
            <span aria-hidden className="absolute top-0 left-0 flex size-6 items-center justify-center rounded-md border border-brand-500 bg-slate-50 lg:relative dark:bg-slate-950">
              <span className="size-2 rounded-xs bg-brand-500" />
            </span>
            <h3 className="font-semibold text-slate-900 lg:mt-4 dark:text-white">{title}</h3>
            <p className="mt-1 max-w-sm text-sm text-slate-700 dark:text-slate-300">{text}</p>
          </li>
        ))}
      </ol>
      <ul className="mt-12 grid gap-x-10 gap-y-8 border-t border-(--panel-line) pt-10 sm:grid-cols-2">
        {facts.map(({ Icon, title, text }) => (
          <li key={title} className="reveal flex gap-4">
            <Icon className="mt-0.5 size-6 shrink-0 text-brand-600 dark:text-brand-300" strokeWidth={1.5} aria-hidden />
            <div>
              <h3 className="font-semibold text-slate-900 dark:text-white">{title}</h3>
              <p className="mt-1 max-w-prose text-sm text-slate-700 dark:text-slate-300">{text}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export async function Principle() {
  const t = await getTranslations("landing");
  return (
    <section aria-labelledby="principle" className="mx-auto max-w-shell px-4 sm:px-6">
      <div className="reveal rounded-xl border border-amber-500/40 bg-amber-500/10 p-5 sm:p-6">
        <h2 id="principle" className="text-lg font-semibold text-amber-950 dark:text-amber-100">
          {t("principleTitle")}
        </h2>
        <p className="mt-2 max-w-4xl text-amber-900 dark:text-amber-200">{t("principleText")}</p>
      </div>
    </section>
  );
}

export async function FinalCall({ loggedIn }: { loggedIn: boolean }) {
  const t = await getTranslations("home");
  const tl = await getTranslations("landing");
  return (
    <section aria-labelledby="home-final" className={cx(wrap, "reveal flex flex-col items-start justify-between gap-6 sm:flex-row sm:items-end")}>
      <div>
        <Heading id="home-final">{t("finalTitle")}</Heading>
        <p className="mt-3 text-slate-700 dark:text-slate-300">{t("finalText")}</p>
      </div>
      <Link href={loggedIn ? "/dashboard" : "/register"} className={buttonClass("primary", "lg")}>
        {loggedIn ? tl("ctaDashboard") : tl("ctaRegister")}
        <ArrowRight className="size-5" aria-hidden />
      </Link>
    </section>
  );
}
