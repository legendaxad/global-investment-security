import type { Metadata } from "next";
import { getTranslations } from "next-intl/server";
import { Suspense } from "react";

import { CompareView } from "./compare-view";

export async function generateMetadata(): Promise<Metadata> {
  return { title: (await getTranslations("nav"))("compare") };
}

export default function ComparePage() {
  return (
    <Suspense>
      <CompareView />
    </Suspense>
  );
}
