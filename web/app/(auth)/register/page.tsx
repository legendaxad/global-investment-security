import type { Metadata } from "next";
import Link from "next/link";
import { getTranslations } from "next-intl/server";

import { RegisterForm, type RegistrationMode } from "./register-form";
import { Card } from "@/components/ui";
import { callBackend } from "@/lib/server/backend";

// Asks the backend for the registration mode on every request.
export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("auth"))("registerTitle") };
}

const MODES: ReadonlyArray<RegistrationMode | "closed"> = ["open", "invite", "closed"];

/** REGISTRATION_MODE from the backend. If it can't be read, show the invite field: the
 * backend decides anyway, and asking for a code is the safe guess for production. */
async function registrationMode(): Promise<RegistrationMode | "closed"> {
  try {
    const response = await callBackend({ method: "GET", path: "auth/registration" });
    if (response.ok) {
      const { mode } = (await response.json()) as { mode?: unknown };
      const known = MODES.find((m) => m === mode);
      if (known) return known;
    }
  } catch {
    // fall through
  }
  return "invite";
}

type SP = Promise<Record<string, string | string[] | undefined>>;

export default async function RegisterPage({ searchParams }: { searchParams: SP }) {
  const mode = await registrationMode();
  if (mode === "closed") {
    const t = await getTranslations("auth");
    return (
      <Card>
        <h1 className="text-2xl font-semibold text-slate-900 dark:text-white">{t("closedTitle")}</h1>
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
  return <RegisterForm mode={mode} initialInvite={initialInvite} />;
}
