import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { CommunityView } from "./community-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("community"))("title") };
}

export default function CommunityPage() {
  return <CommunityView />;
}
