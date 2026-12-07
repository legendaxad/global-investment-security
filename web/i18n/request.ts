/**
 * next-intl without URL prefixes: the language comes from the NEXT_LOCALE cookie (set from
 * the user's profile on login and by the language switcher), else from the browser.
 */
import { cookies, headers } from "next/headers";
import { getRequestConfig } from "next-intl/server";

import { isLocale, negotiate } from "@/lib/locales";
import { loadMessages } from "@/lib/messages";

export default getRequestConfig(async () => {
  const fromCookie = (await cookies()).get("NEXT_LOCALE")?.value;
  const locale = isLocale(fromCookie) ? fromCookie : negotiate((await headers()).get("accept-language"));
  return {
    locale,
    messages: await loadMessages(locale),
    // Missing keys already fall back to English (merged catalogs); never crash on one.
    onError(error) {
      if (process.env.NODE_ENV === "development") console.warn(error.message);
    },
    getMessageFallback({ namespace, key }) {
      return [namespace, key].filter(Boolean).join(".");
    },
  };
});
