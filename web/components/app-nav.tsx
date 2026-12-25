"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bell,
  BriefcaseBusiness,
  ChartCandlestick,
  ChartLine,
  ChevronDown,
  CircleUserRound,
  Coins,
  FlaskConical,
  Gauge,
  List,
  LogOut,
  Menu,
  Search,
  Settings,
  ShieldCheck,
  Siren,
  Sparkles,
  UserRound,
  UsersRound,
  Trophy,
  X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { api, request } from "@/lib/api";
import { useMe } from "@/lib/hooks";
import type { NotificationsPage } from "@/lib/types";

import { LanguageSwitcher } from "./language-switcher";
import { ThemeToggle } from "./theme-toggle";
import { cx } from "./ui";

type NavKey =
  | "search"
  | "assistant"
  | "community"
  | "paper"
  | "leaderboard"
  | "watchlists"
  | "compare"
  | "dividends"
  | "alerts"
  | "profile"
  | "settings"
  | "admin";
// paper: shown only when the simulator is enabled for this user (PAPER_TRADING_ENABLED).
// exclude: sub-paths that belong to another item (the leaderboard lives under /paper).
type NavItem = { href: string; key: NavKey; Icon: LucideIcon; exact?: boolean; paper?: boolean; exclude?: string };

// The Dashboard has no link of its own: the GIS logo at the start of the bar goes there.
const SEARCH: NavItem = { href: "/search", key: "search", Icon: Search };
const ASSISTANT: NavItem = { href: "/assistant", key: "assistant", Icon: Sparkles };
const COMMUNITY: NavItem = { href: "/community", key: "community", Icon: UsersRound };
// The rest share two dropdowns, so the bar stays short in every language.
const MARKETS: NavItem[] = [
  { href: "/compare", key: "compare", Icon: ChartLine },
  { href: "/dividends", key: "dividends", Icon: Coins },
  { href: "/paper/leaderboard", key: "leaderboard", Icon: Trophy, paper: true },
];
const PORTFOLIO: NavItem[] = [
  { href: "/paper", key: "paper", Icon: FlaskConical, paper: true, exclude: "/paper/leaderboard" },
  { href: "/watchlists", key: "watchlists", Icon: List },
  { href: "/alerts", key: "alerts", Icon: Siren },
];
// The profile menu at the end of the bar (Language and Log out sit below these).
const ACCOUNT: NavItem[] = [
  { href: "/settings#profile", key: "profile", Icon: UserRound },
  { href: "/settings", key: "settings", Icon: Settings, exact: true },
];
// Shown to the superadmin only (everyone else gets a 404 there anyway).
const ADMIN: NavItem = { href: "/admin", key: "admin", Icon: Gauge };

type MenuName = "markets" | "portfolio" | "account";

export const unreadKey = ["notifications", "unread"] as const;

function useUnreadCount(): number {
  const { data } = useQuery({
    queryKey: unreadKey,
    queryFn: () => api<NotificationsPage>("notifications", { query: { limit: 50 } }),
    refetchInterval: 60_000,
  });
  return data?.items.filter((n) => !n.read_at && n.status !== "expired").length ?? 0;
}

function isActive(pathname: string, item: NavItem): boolean {
  if (item.href.includes("#")) return false; // a section of a page: its page link is the active one
  if (item.exclude && (pathname === item.exclude || pathname.startsWith(`${item.exclude}/`))) return false;
  return pathname === item.href || (!item.exact && pathname.startsWith(`${item.href}/`));
}

const linkBase = "flex min-h-10 items-center gap-2 whitespace-nowrap rounded-md px-3 text-sm font-medium";
const activeCls = "bg-brand-50 text-brand-700 dark:bg-slate-800 dark:text-white";
const idleCls =
  "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-white";
const panelCls =
  "absolute top-full z-40 mt-2 rounded-lg border border-slate-200 bg-white p-1 shadow-lg dark:border-slate-800 dark:bg-slate-900";

export function AppNav() {
  const t = useTranslations("nav");
  const tc = useTranslations("common");
  const pathname = usePathname();
  const router = useRouter();
  // Menus belong to the page they were opened on: navigating closes them.
  const [mobileAt, setMobileAt] = useState<string | null>(null);
  const mobileOpen = mobileAt === pathname;
  const [menu, setMenu] = useState<{ name: MenuName; at: string } | null>(null);
  const openMenu = menu?.at === pathname ? menu.name : null;
  const toggles = useRef<Partial<Record<MenuName, HTMLButtonElement | null>>>({});
  const [leaving, setLeaving] = useState(false);
  const unread = useUnreadCount();
  const queryClient = useQueryClient();
  const { data: me } = useMe();

  // An open dropdown closes on a click outside it, or on Escape (focus goes back to its button).
  useEffect(() => {
    if (!openMenu) return;
    function onPointer(e: PointerEvent) {
      if (!(e.target instanceof Element) || !e.target.closest(`[data-nav-menu="${openMenu}"]`)) setMenu(null);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key !== "Escape") return;
      setMenu(null);
      if (openMenu) toggles.current[openMenu]?.focus();
    }
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [openMenu]);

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

  const account = [...ACCOUNT, ...(me?.is_superadmin ? [ADMIN] : [])];
  const allowed = (item: NavItem) => !item.paper || me?.paper_trading === true;
  const markets = MARKETS.filter(allowed);
  const portfolio = PORTFOLIO.filter(allowed);
  const accountActive = account.some((item) => isActive(pathname, item));
  const onDashboard = pathname === "/dashboard";

  const closeAll = () => {
    setMenu(null);
    setMobileAt(null);
  };

  const renderLink = (item: NavItem, wide = false) => {
    const active = isActive(pathname, item);
    return (
      <li key={item.href}>
        <Link
          href={item.href}
          onClick={closeAll}
          aria-current={active ? "page" : undefined}
          className={cx(linkBase, wide && "w-full", active ? activeCls : idleCls)}
        >
          <item.Icon className="size-4 shrink-0" aria-hidden />
          {t(item.key)}
        </Link>
      </li>
    );
  };

  const menuButton = (name: MenuName, active: boolean, label: string, content: ReactNode, className: string) => (
    <button
      type="button"
      ref={(el) => {
        toggles.current[name] = el;
      }}
      aria-expanded={openMenu === name}
      aria-controls={`nav-menu-${name}`}
      aria-label={name === "account" ? label : undefined}
      onClick={() => setMenu(openMenu === name ? null : { name, at: pathname })}
      className={cx(className, active || openMenu === name ? activeCls : idleCls)}
    >
      {content}
    </button>
  );

  const dropdown = (name: MenuName, label: string, Icon: LucideIcon, items: NavItem[]) => (
    <li className="relative" data-nav-menu={name}>
      {menuButton(
        name,
        items.some((item) => isActive(pathname, item)),
        label,
        <>
          <Icon className="size-4" aria-hidden />
          {label}
          <ChevronDown className={cx("size-4 transition-transform", openMenu === name && "rotate-180")} aria-hidden />
        </>,
        linkBase,
      )}
      {openMenu === name && (
        <ul id={`nav-menu-${name}`} className={cx(panelCls, "left-0 w-56")}>
          {items.map((item) => renderLink(item, true))}
        </ul>
      )}
    </li>
  );

  const logoutButton = (
    <button
      type="button"
      onClick={() => void logout()}
      disabled={leaving}
      className={cx(linkBase, "w-full", idleCls)}
    >
      <LogOut className="size-4" aria-hidden />
      {leaving ? t("loggingOut") : t("logout")}
    </button>
  );

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur dark:border-slate-800 dark:bg-slate-950/90">
      <div className="mx-auto flex h-14 max-w-6xl items-center gap-2 px-4">
        <Link
          href="/dashboard"
          onClick={closeAll}
          aria-current={onDashboard ? "page" : undefined}
          title={t("dashboard")}
          className={cx(
            "-ml-2 flex shrink-0 items-center gap-2 rounded-md px-2 py-1.5 font-semibold text-slate-900 dark:text-white",
            onDashboard ? "bg-brand-50 dark:bg-slate-800" : "hover:bg-slate-100 dark:hover:bg-slate-800",
          )}
        >
          <ShieldCheck className="size-6 text-brand-600" aria-hidden />
          <span className="hidden whitespace-nowrap sm:inline lg:hidden">{tc("appName")}</span>
          <span className="sm:hidden lg:inline">GIS</span>
          <span className="sr-only">{t("dashboard")}</span>
        </Link>

        <nav aria-label={t("main")} className="ml-2 hidden min-w-0 flex-1 lg:block">
          <ul className="flex items-center gap-1">
            {renderLink(SEARCH)}
            {renderLink(ASSISTANT)}
            {renderLink(COMMUNITY)}
            {dropdown("markets", t("markets"), ChartCandlestick, markets)}
            {dropdown("portfolio", t("portfolio"), BriefcaseBusiness, portfolio)}
          </ul>
        </nav>

        <div className="ml-auto flex shrink-0 items-center gap-1">
          <Link
            href="/notifications"
            onClick={closeAll}
            aria-current={pathname.startsWith("/notifications") ? "page" : undefined}
            title={t("notifications")}
            className={cx(
              "relative inline-flex size-10 items-center justify-center rounded-md",
              pathname.startsWith("/notifications") ? activeCls : idleCls,
            )}
          >
            <Bell className="size-5" aria-hidden />
            <span className="sr-only">{t("notifications")}</span>
            {unread > 0 && (
              <span className="absolute right-0.5 top-0.5 min-w-4 rounded-full bg-red-600 px-1 text-center text-[10px] font-semibold leading-4 text-white">
                <span aria-hidden>{unread > 49 ? "50+" : unread}</span>
                <span className="sr-only">{t("unread", { count: unread })}</span>
              </span>
            )}
          </Link>
          <ThemeToggle />

          <div className="relative hidden lg:block" data-nav-menu="account">
            {menuButton(
              "account",
              accountActive,
              t("accountMenu"),
              <>
                <CircleUserRound className="size-6" aria-hidden />
                <ChevronDown className={cx("size-3.5 transition-transform", openMenu === "account" && "rotate-180")} aria-hidden />
              </>,
              "inline-flex min-h-10 items-center gap-0.5 rounded-md px-1.5",
            )}
            {openMenu === "account" && (
              <div id="nav-menu-account" className={cx(panelCls, "right-0 w-64")}>
                {me && (
                  <div className="border-b border-slate-200 px-3 pb-2 pt-1.5 dark:border-slate-800">
                    {me.display_name && <p className="truncate text-sm font-semibold text-slate-900 dark:text-white">{me.display_name}</p>}
                    <p className="truncate text-xs text-slate-500 dark:text-slate-400">{me.email}</p>
                  </div>
                )}
                <ul className="py-1">{account.map((item) => renderLink(item, true))}</ul>
                <div className="border-t border-slate-200 px-3 py-2 dark:border-slate-800">
                  <LanguageSwitcher loggedIn />
                </div>
                <div className="border-t border-slate-200 pt-1 dark:border-slate-800">{logoutButton}</div>
              </div>
            )}
          </div>

          <button
            type="button"
            className="relative inline-flex size-10 items-center justify-center rounded-md hover:bg-slate-100 lg:hidden dark:hover:bg-slate-800"
            aria-expanded={mobileOpen}
            aria-controls="mobile-nav"
            aria-label={mobileOpen ? t("closeMenu") : t("openMenu")}
            onClick={() => setMobileAt(mobileOpen ? null : pathname)}
          >
            {mobileOpen ? <X className="size-5" aria-hidden /> : <Menu className="size-5" aria-hidden />}
          </button>
        </div>
      </div>

      {mobileOpen && (
        <nav id="mobile-nav" aria-label={t("main")} className="border-t border-slate-200 px-4 pb-4 pt-2 lg:hidden dark:border-slate-800">
          <ul className="flex flex-col gap-1">
            {renderLink(SEARCH, true)}
            {renderLink(ASSISTANT, true)}
            {renderLink(COMMUNITY, true)}
          </ul>
          {(
            [
              ["markets", markets],
              ["portfolio", portfolio],
              ["profile", account],
            ] as const
          ).map(([heading, items]) => (
            <div key={heading}>
              <p className="mt-3 px-3 text-xs font-semibold uppercase tracking-wide text-slate-500">{t(heading)}</p>
              <ul className="mt-1 flex flex-col gap-1">{items.map((item) => renderLink(item, true))}</ul>
            </div>
          ))}
          <div className="mt-3 flex items-center justify-between gap-3 border-t border-slate-200 pt-3 dark:border-slate-800">
            <LanguageSwitcher loggedIn />
            <div>{logoutButton}</div>
          </div>
        </nav>
      )}
    </header>
  );
}
