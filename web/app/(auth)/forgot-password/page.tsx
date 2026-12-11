import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { turnstileSiteKey } from "@/lib/server/config";

import { ForgotPasswordForm } from "./forgot-password-form";

// TURNSTILE_SITE_KEY is read at request time, not baked in at build time.
export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("auth"))("forgotTitle") };
}

export default function ForgotPasswordPage() {
  return <ForgotPasswordForm siteKey={turnstileSiteKey()} />;
}
