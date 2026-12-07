import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { SearchView } from "./search-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("nav"))("search") };
}

export default function SearchPage() {
  return <SearchView />;
}
