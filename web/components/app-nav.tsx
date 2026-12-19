"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, ChartLine, Coins, FlaskConical, Gauge, LayoutDashboard, List, LogOut, Menu, Search, Settings, ShieldCheck, Siren, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { api, request } from "@/lib/api";
import { useMe } from "@/lib/hooks";
import type { NotificationsPage } from "@/lib/types";

import { LanguageSwitcher } from "./language-switcher";
import { ThemeToggle } from "./theme-toggle";
import { cx } from "./ui";

const LINKS = [
  { href: "/dashboard", key: "dashboard", Icon: LayoutDashboard },
  { href: "/search", key: "search", Icon: Search },
  { href: "/compare", key: "compare", Icon: ChartLine },
  { href: "/watchlists", key: "watchlists", Icon: List },
  { href: "/dividends", key: "dividends", Icon: Coins },
  { href: "/alerts", key: "alerts", Icon: Siren },
  { href: "/notifications", key: "notifications", Icon: Bell },
  { href: "/settings", key: "settings", Icon: Settings },
] as const;

// Shown when the simulator is enabled for this user (PAPER_TRADING_ENABLED).
const PAPER_LINK = { href: "/paper", key: "paper", Icon: FlaskConical } as const;

// Shown to the superadmin only (everyone else gets a 404 there anyway).
const ADMIN_LINK = { href: "/admin", key: "admin", Icon: Gauge } as const;

export const unreadKey = ["notifications", "unread"] as const;

function useUnreadCount(): number {
  const { data } = useQuery({
    queryKey: unreadKey,
    queryFn: () => api<NotificationsPage>("notifications", { query: { limit: 50 } }),
    refetchInterval: 60_000,
  });
  return data?.items.filter((n) => !n.read_at && n.status !== "expired").length ?? 0;
}

export function AppNav() {
  const t = useTranslations("nav");
  const tc = useTranslations("common");
  const pathname = usePathname();
  const router = useRouter();
  // The mobile menu belongs to the page it was opened on: navigating closes it.
  const [openAt, setOpenAt] = useState<string | null>(null);
  const open = openAt === pathname;
  const [leaving, setLeaving] = useState(false);
  const unread = useUnreadCount();
  const queryClient = useQueryClient();
  const { data: me } = useMe();

  async function logout() {
    setLeaving(true);
    try {
      await request("/api/auth/logout", { method: "POST" });
    } finally {
      queryClient.clear();
      router.replace("/login");
      router.refresh();
    }
  }

  // Paper trading sits after Dividends; Admin stays last.
  const items = [
    ...LINKS.slice(0, 5),
    ...(me?.paper_trading ? [PAPER_LINK] : []),
    ...LINKS.slice(5),
    ...(me?.is_superadmin ? [ADMIN_LINK] : []),
  ];
  // Desktop (compact): below 2xl only the current page keeps its label, the rest show an
  // icon with a tooltip, so up to ten links fit. The mobile menu always shows labels.
  const renderLinks = (compact: boolean) => items.map(({ href, key, Icon }) => {
    const active = pathname === href || pathname.startsWith(`${href}/`);
    return (
      <li key={href}>
        <Link
          href={href}
          title={compact && !active ? t(key) : undefined}
          aria-current={active ? "page" : undefined}
          className={cx(
            "flex min-h-10 items-center gap-2 whitespace-nowrap rounded-md px-3 text-sm font-medium",
            active
              ? "bg-brand-50 text-brand-700 dark:bg-slate-800 dark:text-white"
              : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white",
          )}
        >
          <Icon className="size-4" aria-hidden />
          <span className={compact && !active ? "sr-only 2xl:not-sr-only" : undefined}>{t(key)}</span>
          {key === "notifications" && unread > 0 && (
            <span className="ml-auto rounded-full bg-red-600 px-1.5 text-xs font-semibold text-white lg:ml-0">
              <span aria-hidden>{unread > 49 ? "50+" : unread}</span>
              <span className="sr-only">{t("unread", { count: unread })}</span>
            </span>
          )}
        </Link>
      </li>
    );
  });

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur dark:border-slate-800 dark:bg-slate-950/90">
      <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4">
        <Link href="/dashboard" className="flex items-center gap-2 font-semibold text-slate-900 dark:text-white">
          <ShieldCheck className="size-6 text-brand-600" aria-hidden />
          <span className="hidden whitespace-nowrap sm:inline lg:hidden">{tc("appName")}</span>
          <span className="sm:hidden lg:inline" title={tc("appName")}>GIS</span>
        </Link>
        <nav aria-label={t("main")} className="ml-2 hidden flex-1 lg:block">
          <ul className="flex items-center gap-0.5 xl:gap-1">{renderLinks(true)}</ul>
        </nav>
        <div className="ml-auto flex items-center gap-1">
          <div className="hidden sm:block">
            <LanguageSwitcher loggedIn />
          </div>
          <ThemeToggle />
          <button
            type="button"
            onClick={() => void logout()}
            disabled={leaving}
            className="hidden min-h-9 items-center gap-1.5 whitespace-nowrap rounded-md px-2 text-sm text-slate-600 hover:bg-slate-100 lg:inline-flex dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <LogOut className="size-4" aria-hidden />
            {leaving ? t("loggingOut") : t("logout")}
          </button>
          <button
            type="button"
            className="relative inline-flex size-10 items-center justify-center rounded-md hover:bg-slate-100 lg:hidden dark:hover:bg-slate-800"
            aria-expanded={open}
            aria-controls="mobile-nav"
            aria-label={open ? t("closeMenu") : t("openMenu")}
            onClick={() => setOpenAt(open ? null : pathname)}
          >
            {open ? <X className="size-5" aria-hidden /> : <Menu className="size-5" aria-hidden />}
            {!open && unread > 0 && <span className="absolute right-1.5 top-1.5 size-2 rounded-full bg-red-600" aria-hidden />}
          </button>
        </div>
      </div>
      {open && (
        <nav id="mobile-nav" aria-label={t("main")} className="border-t border-slate-200 px-4 pb-4 pt-2 lg:hidden dark:border-slate-800">
          <ul className="flex flex-col gap-1">{renderLinks(false)}</ul>
          <div className="mt-3 flex items-center justify-between gap-3 border-t border-slate-200 pt-3 dark:border-slate-800">
            <LanguageSwitcher loggedIn />
            <button
              type="button"
              onClick={() => void logout()}
              disabled={leaving}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-md px-3 text-sm font-medium text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <LogOut className="size-4" aria-hidden />
              {leaving ? t("loggingOut") : t("logout")}
            </button>
          </div>
        </nav>
      )}
    </header>
  );
}
