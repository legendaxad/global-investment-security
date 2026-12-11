import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { RequestAccessForm } from "./request-access-form";
import { turnstileSiteKey } from "@/lib/server/config";

// TURNSTILE_SITE_KEY is read at request time, not baked in at build time.
export const dynamic = "force-dynamic";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("access"))("title") };
}

export default function RequestAccessPage() {
  return <RequestAccessForm siteKey={turnstileSiteKey()} />;
}
