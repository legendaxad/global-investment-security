"use client";

import { useRouter } from "next/navigation";
import { useLocale } from "next-intl";
import { useEffect, useRef } from "react";

import { useMe } from "@/lib/hooks";

/**
 * The profile language wins. Fetching /users/me through the BFF already updated the
 * language cookie; if the page was rendered in another language, re-render it once.
 */
export function LocaleSync() {
  const { data } = useMe();
  const locale = useLocale();
  const router = useRouter();
  const done = useRef(false);
  useEffect(() => {
    if (data && data.language !== locale && !done.current) {
      done.current = true;
      router.refresh();
    }
  }, [data, locale, router]);
  return null;
}
