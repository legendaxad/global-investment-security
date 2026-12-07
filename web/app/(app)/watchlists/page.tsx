import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { WatchlistsView } from "./watchlists-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("nav"))("watchlists") };
}

export default function WatchlistsPage() {
  return <WatchlistsView />;
}
