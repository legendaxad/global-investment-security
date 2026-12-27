"use client";

import { Monitor, Moon, Sun } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSyncExternalStore } from "react";

type Theme = "system" | "light" | "dark";
const ORDER: Theme[] = ["system", "light", "dark"];

function subscribe(onChange: () => void): () => void {
  window.addEventListener("themechange", onChange);
  return () => window.removeEventListener("themechange", onChange);
}

/** The theme the server rendered into <html data-theme>, updated by next() below. */
function currentTheme(): Theme {
  const value = document.documentElement.dataset.theme as Theme | undefined;
  return value && ORDER.includes(value) ? value : "system";
}

/** Cycles system -> light -> dark. Stored in a plain "theme" cookie (not a secret) so the
 * server renders the right theme on the first paint without any inline script. */
export function ThemeToggle() {
  const t = useTranslations("nav");
  const theme = useSyncExternalStore(subscribe, currentTheme, () => "system" as Theme);

  function next() {
    const value = ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length]!;
    document.documentElement.dataset.theme = value;
    const secure = window.location.protocol === "https:" ? "; Secure" : "";
    document.cookie = `theme=${value}; Path=/; Max-Age=31536000; SameSite=Lax${secure}`;
    window.dispatchEvent(new Event("themechange"));
  }

  const Icon = theme === "dark" ? Moon : theme === "light" ? Sun : Monitor;
  const label = { system: t("themeSystem"), light: t("themeLight"), dark: t("themeDark") }[theme];
  return (
    <button
      type="button"
      onClick={next}
      aria-label={t("switchTheme", { current: label })}
      title={label}
      className="inline-flex size-9 items-center justify-center rounded-md text-slate-600 transition-colors hover:bg-slate-500/12 hover:text-slate-900 dark:text-slate-300 dark:hover:text-white"
    >
      <Icon key={theme} className="arrive size-5" aria-hidden />
    </button>
  );
}
