import { cookies } from "next/headers";

/** True if the browser holds a session (only checks cookie presence; the BFF validates). */
export async function hasSessionCookie(): Promise<boolean> {
  const store = await cookies();
  return Boolean(store.get("gis_at")?.value || store.get("gis_sess")?.value);
}
