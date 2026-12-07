import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { TwoFactorForm } from "./two-factor-form";
import { safeNext } from "@/lib/safe-next";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("auth"))("twofaTitle") };
}

export default async function TwoFactorPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = await searchParams;
  return <TwoFactorForm next={safeNext(typeof params.next === "string" ? params.next : null)} />;
}
