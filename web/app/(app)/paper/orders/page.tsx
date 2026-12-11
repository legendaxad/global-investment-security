import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { PaperOrdersView } from "./orders-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("paper"))("ordersTitle") };
}

export default function PaperOrdersPage() {
  return <PaperOrdersView />;
}
