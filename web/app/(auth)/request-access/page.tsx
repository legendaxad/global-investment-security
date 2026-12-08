import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { RequestAccessForm } from "./request-access-form";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("access"))("title") };
}

export default function RequestAccessPage() {
  return <RequestAccessForm />;
}
