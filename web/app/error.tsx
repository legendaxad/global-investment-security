"use client";

import { useTranslations } from "next-intl";

import { Button } from "@/components/ui";

// Never shows the error itself (it could contain internal details).
export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  const t = useTranslations("common");
  return (
    <main id="main" className="arrive mx-auto flex max-w-md flex-1 flex-col items-center justify-center gap-3 px-4 py-16 text-center">
      <h1 className="text-3xl font-semibold tracking-tight text-balance">{t("somethingWrong")}</h1>
      <Button onClick={reset}>{t("retry")}</Button>
    </main>
  );
}
