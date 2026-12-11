import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { PaperView } from "./paper-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("nav"))("paper") };
}

export default function PaperPage() {
  return <PaperView />;
}
