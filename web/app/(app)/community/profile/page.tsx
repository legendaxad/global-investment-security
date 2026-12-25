import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";

import { CommunityProfileView } from "./profile-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("community"))("profileTitle") };
}

export default function CommunityProfilePage() {
  return <CommunityProfileView />;
}
