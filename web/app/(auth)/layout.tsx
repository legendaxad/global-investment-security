import type { ReactNode } from "react";

import { CoreScene } from "@/components/fx/core-scene";
import { PublicHeader } from "@/components/public-header";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <>
      <PublicHeader loggedIn={false} />
      <main id="main" className="mx-auto grid w-full max-w-shell flex-1 items-center gap-10 px-4 py-10 sm:px-6 sm:py-14 lg:grid-cols-2">
        <div className="arrive mx-auto w-full max-w-md lg:order-2">{children}</div>
        <CoreScene resting={0.3} className="hidden max-w-[36rem] lg:order-1 lg:block" />
      </main>
    </>
  );
}
