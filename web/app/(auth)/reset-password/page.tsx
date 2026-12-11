import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { ResetPasswordForm } from "./reset-password-form";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("auth"))("resetTitle"), referrer: "no-referrer" };
}

/** Opened from a link the superadmin made in the bot (/user → Reset link). The token is in
 * the URL fragment, so it never reaches the server logs; the form reads it in the browser. */
export default function ResetPasswordPage() {
  return <ResetPasswordForm />;
}
