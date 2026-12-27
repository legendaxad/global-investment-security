import { getLocale, getTranslations } from "next-intl/server";

import { PublicHeader } from "@/components/public-header";
import { intlLocale } from "@/lib/locales";
import { hasSessionCookie } from "@/lib/server/session";

/** Date the legal texts last changed (shown on both pages). */
export const LEGAL_UPDATED = "2026-12-27";

interface Section {
  h: string;
  p: string;
}

/** Contact address for privacy requests, from CONTACT_EMAIL (read at runtime, not inlined). */
function contactEmail(): string | null {
  const value = process.env["CONTACT_EMAIL"]?.trim();
  return value && /^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(value) ? value : null;
}

export async function LegalPage({ kind }: { kind: "privacy" | "terms" }) {
  const t = await getTranslations("legal");
  const locale = await getLocale();
  const loggedIn = await hasSessionCookie();
  const sections = Object.values(t.raw(`${kind}Sections`) as Record<string, Section>);
  const email = contactEmail();
  const date = new Intl.DateTimeFormat(intlLocale(locale), { dateStyle: "long", timeZone: "UTC" }).format(new Date(`${LEGAL_UPDATED}T00:00:00Z`));
  return (
    <>
      <PublicHeader loggedIn={loggedIn} />
      <main id="main" className="mx-auto grid w-full max-w-shell flex-1 items-start gap-x-14 gap-y-8 px-4 py-10 sm:px-6 sm:py-14 lg:grid-cols-[minmax(0,1fr)_17rem]">
        <article className="max-w-3xl space-y-8">
          <header className="space-y-3">
            <h1 className="text-3xl font-semibold tracking-tight text-balance text-slate-900 sm:text-5xl dark:text-white">{t(`${kind}Title`)}</h1>
            <p className="text-sm text-slate-600 dark:text-slate-400">{t("lastUpdated", { date })}</p>
            <p className="text-lg text-slate-700 dark:text-slate-300">{t(`${kind}Intro`)}</p>
          </header>
          {sections.map((s, i) => (
            <section key={s.h} id={`s${i + 1}`} className="scroll-mt-24 space-y-2">
              <h2 className="text-xl font-semibold text-slate-900 dark:text-slate-100">{s.h}</h2>
              <p className="leading-relaxed text-slate-700 dark:text-slate-300">{s.p}</p>
            </section>
          ))}
          {email && (
            <p className="border-t border-(--panel-line) pt-4 text-slate-700 dark:text-slate-300">
              {t.rich("contact", { email: () => <a className="underline underline-offset-2" href={`mailto:${email}`}>{email}</a> })}
            </p>
          )}
        </article>
        <nav aria-label={t("contents")} className="sticky top-24 hidden max-h-[calc(100dvh-8rem)] overflow-y-auto border-l border-(--panel-line) pl-4 lg:block">
          <ul className="space-y-1 text-sm">
            {sections.map((s, i) => (
              <li key={s.h}>
                <a href={`#s${i + 1}`} className="block py-1 text-slate-600 transition-colors hover:text-slate-900 dark:text-slate-400 dark:hover:text-white">
                  {s.h}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </main>
    </>
  );
}
