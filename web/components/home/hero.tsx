import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { CoreScene } from "@/components/fx/core-scene";
import { Magnetic } from "@/components/fx/magnetic";
import { buttonClass } from "@/lib/classes";

export async function Hero({ loggedIn, offerAccessRequest }: { loggedIn: boolean; offerAccessRequest: boolean }) {
  const t = await getTranslations("landing");
  const words = t("title").split(" ");
  return (
    <section className="mx-auto grid max-w-shell items-center px-4 pt-10 sm:px-6 lg:min-h-[calc(100svh-4rem)] lg:grid-cols-12 lg:pt-0">
      <div className="relative z-10 lg:col-span-7 lg:col-start-1 lg:row-start-1">
        <h1 className="max-w-[14ch] text-[clamp(2.4rem,9.2vw,3.6rem)] leading-[1.02] font-bold tracking-tight text-slate-900 uppercase lg:text-[clamp(3.4rem,5.6vw,5.4rem)] dark:text-white">
          {words.map((word, i) => (
            <span key={i} className="inline-block" style={{ animation: `rise 900ms var(--ease-mech) ${150 + i * 90}ms backwards` }}>
              {word}
              {i < words.length - 1 && <span className="whitespace-pre"> </span>}
            </span>
          ))}
        </h1>
        <div className="stagger">
          <p className="mt-6 max-w-xl text-lg text-pretty text-slate-700 dark:text-slate-300">{t("subtitle")}</p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            {loggedIn ? (
              <Magnetic>
                <Link href="/dashboard" className={buttonClass("primary", "lg")}>
                  {t("ctaDashboard")}
                  <ArrowRight className="size-5" aria-hidden />
                </Link>
              </Magnetic>
            ) : (
              <>
                <Magnetic>
                  <Link href="/register" className={buttonClass("primary", "lg")}>
                    {t("ctaRegister")}
                    <ArrowRight className="size-5" aria-hidden />
                  </Link>
                </Magnetic>
                <Link href="/login" className={buttonClass("secondary", "lg")}>
                  {t("ctaLogin")}
                </Link>
                {offerAccessRequest && (
                  <Link href="/request-access" className="inline-flex min-h-11 items-center px-2 font-medium text-brand-700 underline-offset-4 hover:underline dark:text-brand-100">
                    {t("ctaRequestAccess")}
                  </Link>
                )}
              </>
            )}
          </div>
          <p className="mt-6 text-sm text-slate-600 dark:text-slate-400">{t("eyebrow")}</p>
        </div>
      </div>
      <CoreScene className="-mx-6 -mt-4 sm:mx-auto sm:w-[34rem] lg:col-span-7 lg:col-start-6 lg:row-start-1 lg:mx-0 lg:-mr-28 lg:mt-0 lg:w-auto" />
    </section>
  );
}
