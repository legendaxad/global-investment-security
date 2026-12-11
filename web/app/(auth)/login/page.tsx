import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { LoginForm } from "./login-form";
import { safeNext } from "@/lib/safe-next";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("auth"))("loginTitle") };
}

type SP = Promise<Record<string, string | string[] | undefined>>;

export default async function LoginPage({ searchParams }: { searchParams: SP }) {
  const params = await searchParams;
  const raw = typeof params.next === "string" ? params.next : null;
  return <LoginForm next={safeNext(raw)} registered={params.registered === "1"} sessionEnded={raw !== null} reset={params.reset === "1"} />;
}
