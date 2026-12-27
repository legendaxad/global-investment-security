import type { Metadata } from "next";
import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { RegisterForm } from "./register-form";
import { Card } from "@/components/ui";
import { turnstileSiteKey } from "@/lib/server/config";
import { registrationMode } from "@/lib/server/registration";

// Asks the backend for the registration mode on every request.
export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("auth"))("registerTitle") };
}

type SP = Promise<Record<string, string | string[] | undefined>>;

export default async function RegisterPage({ searchParams }: { searchParams: SP }) {
  const mode = await registrationMode();
  if (mode === "closed") {
    const t = await getTranslations("auth");
    return (
      <Card>
        <h1 className="text-3xl font-semibold tracking-tight text-balance text-slate-900 dark:text-white">{t("closedTitle")}</h1>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">{t("closedText")}</p>
        <p className="mt-4 text-sm">
          <Link href="/request-access" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
            {t("requestAccess")}
          </Link>
        </p>
        <p className="mt-5 text-center text-sm">
          <Link href="/login" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
            {t("loginLink")}
          </Link>
        </p>
      </Card>
    );
  }
  const invite = (await searchParams).invite;
  // A sign-up link from `app.scripts.invites` carries the code: /register?invite=XXXX-...
  const initialInvite = typeof invite === "string" ? invite.slice(0, 40) : "";
  return <RegisterForm mode={mode} initialInvite={initialInvite} siteKey={turnstileSiteKey()} />;
}
