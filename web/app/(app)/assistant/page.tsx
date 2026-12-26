import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { AssistantView } from "./assistant-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("nav"))("assistant") };
}

export default function AssistantPage() {
  return <AssistantView />;
}
