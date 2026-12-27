import type { Metadata, Viewport } from "next";
import { cookies } from "next/headers";
import { NextIntlClientProvider } from "next-intl";
import { getLocale, getTranslations } from "next-intl/server";
import { JetBrains_Mono, Onest, Tektur } from "next/font/google";
import type { ReactNode } from "react";

import { Backdrop } from "@/components/fx/backdrop";
import { PointerLight } from "@/components/fx/pointer-light";
import { Footer } from "@/components/footer";
import { Providers } from "@/components/providers";

import "./globals.css";

// Downloaded at build time and served from our own origin (the CSP allows font-src 'self' only).
const tektur = Tektur({ subsets: ["latin", "latin-ext", "cyrillic"], variable: "--font-tektur", display: "swap" });
const onest = Onest({ subsets: ["latin", "latin-ext", "cyrillic"], variable: "--font-onest", display: "swap" });
const jetbrains = JetBrains_Mono({ subsets: ["latin", "latin-ext", "cyrillic"], variable: "--font-jetbrains", display: "swap", preload: false });

export async function generateMetadata(): Promise<Metadata> {
  const t = await getTranslations("meta");
  return {
    title: { default: t("title"), template: `%s · ${t("title")}` },
    description: t("description"),
    robots: { index: true, follow: true },
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#e9edf3" },
    { media: "(prefers-color-scheme: dark)", color: "#05070b" },
  ],
};

const THEMES = new Set(["light", "dark", "system"]);

export default async function RootLayout({ children }: { children: ReactNode }) {
  const locale = await getLocale();
  const t = await getTranslations("common");
  const themeCookie = (await cookies()).get("theme")?.value;
  const theme = themeCookie && THEMES.has(themeCookie) ? themeCookie : "dark";
  return (
    <html lang={locale} data-theme={theme} className={`${tektur.variable} ${onest.variable} ${jetbrains.variable}`} suppressHydrationWarning>
      <body className="flex min-h-dvh flex-col font-sans">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-white focus:px-3 focus:py-2 focus:text-slate-900"
        >
          {t("skipToContent")}
        </a>
        <Backdrop />
        <PointerLight />
        <NextIntlClientProvider>
          <Providers>
            <div className="flex flex-1 flex-col">{children}</div>
            <Footer />
          </Providers>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
