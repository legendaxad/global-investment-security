import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { LogoMark } from "@/components/logo";
import { buttonClass } from "@/lib/classes";

export default async function NotFound() {
  const t = await getTranslations("common");
  return (
    <main id="main" className="arrive mx-auto flex max-w-md flex-1 flex-col items-center justify-center gap-3 px-4 py-20 text-center">
      <LogoMark className="mb-3 size-14" />
      <h1 className="text-4xl font-semibold tracking-tight text-balance">{t("notFound")}</h1>
      <p className="text-slate-600 dark:text-slate-400">{t("notFoundText")}</p>
      <Link href="/" className={buttonClass("primary") + " mt-4"}>
        {t("goHome")}
      </Link>
    </main>
  );
}
