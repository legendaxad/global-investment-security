import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { DividendsView } from "./dividends-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("nav"))("dividends") };
}

export default function DividendsPage() {
  return <DividendsView />;
}
