import type { ReactNode } from "react";

import { AppNav } from "@/components/app-nav";
import { LocaleSync } from "@/components/locale-sync";

// Pages behind login: proxy.ts already redirected anyone without a session.
export default function AppLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <AppNav />
      <LocaleSync />
      <main id="main" className="mx-auto w-full max-w-shell flex-1 px-4 py-8 sm:px-6">
        {children}
      </main>
    </>
  );
}
