import { getLocale, getTranslations } from "next-intl/server";

import { PublicHeader } from "@/components/public-header";
import { intlLocale } from "@/lib/locales";
import { hasSessionCookie } from "@/lib/server/session";

/** Date the legal texts last changed (shown on both pages). */
export const LEGAL_UPDATED = "2026-12-12";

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
      <main id="main" className="mx-auto w-full max-w-3xl flex-1 px-4 py-10">
        <article className="space-y-6">
          <header className="space-y-2">
            <h1 className="text-2xl font-semibold text-slate-900 sm:text-3xl dark:text-white">{t(`${kind}Title`)}</h1>
            <p className="text-sm text-slate-500 dark:text-slate-400">{t("lastUpdated", { date })}</p>
            <p className="text-slate-700 dark:text-slate-300">{t(`${kind}Intro`)}</p>
          </header>
          {sections.map((s) => (
            <section key={s.h} className="space-y-1.5">
              <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">{s.h}</h2>
              <p className="leading-relaxed text-slate-700 dark:text-slate-300">{s.p}</p>
            </section>
          ))}
          {email && (
            <p className="border-t border-slate-200 pt-4 text-slate-700 dark:border-slate-800 dark:text-slate-300">
              {t.rich("contact", { email: () => <a className="underline underline-offset-2" href={`mailto:${email}`}>{email}</a> })}
            </p>
          )}
        </article>
      </main>
    </>
  );
}
