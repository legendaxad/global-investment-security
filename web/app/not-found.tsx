import Link from "next/link";
import { getTranslations } from "next-intl/server";

export default async function NotFound() {
  const t = await getTranslations("common");
  return (
    <main id="main" className="mx-auto flex max-w-md flex-1 flex-col items-center justify-center gap-3 px-4 py-16 text-center">
      <h1 className="text-2xl font-semibold">{t("notFound")}</h1>
      <p className="text-slate-600 dark:text-slate-400">{t("notFoundText")}</p>
      <Link href="/" className="mt-2 font-medium text-brand-700 underline dark:text-brand-100">
        {t("goHome")}
      </Link>
    </main>
  );
}
