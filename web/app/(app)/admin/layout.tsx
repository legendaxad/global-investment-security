import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { AdminShell } from "@/components/admin/admin-shell";
import { isSuperadmin } from "@/lib/server/admin-gate";
import { ACCESS_COOKIE } from "@/lib/server/cookies";

export const dynamic = "force-dynamic";

// No titles that would leak into history or share sheets; and never indexed.
export const metadata: Metadata = { title: "Admin", robots: { index: false, follow: false } };

// proxy.ts already answered 404 to anyone but the superadmin; this checks again on the server,
// so the admin pages never render for anyone else even if the proxy were skipped.
export default async function AdminLayout({ children }: { children: ReactNode }) {
  const access = (await cookies()).get(ACCESS_COOKIE)?.value;
  if (!(await isSuperadmin(access, await headers()))) notFound();
  return <AdminShell>{children}</AdminShell>;
}
