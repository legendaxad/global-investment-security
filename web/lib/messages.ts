/** Message catalogs: every locale is merged over English, so a missing key shows English. */
import en from "@/messages/en.json";

import type { Locale } from "./locales";

export type Messages = typeof en;
type Tree = { [key: string]: string | Tree };

export function mergeMessages(base: Tree, override: Tree): Tree {
  const out: Tree = { ...base };
  for (const [key, value] of Object.entries(override)) {
    const current = out[key];
    out[key] = typeof value === "object" && typeof current === "object" ? mergeMessages(current, value) : value;
  }
  return out;
}

export async function loadMessages(locale: Locale): Promise<Messages> {
  if (locale === "en") return en;
  const own = (await import(`@/messages/${locale}.json`)).default as Tree;
  return mergeMessages(en as unknown as Tree, own) as unknown as Messages;
}
