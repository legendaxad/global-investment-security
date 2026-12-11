"use client";

/**
 * Cloudflare Turnstile widget (the CAPTCHA on sign-up and /request-access).
 *
 * Rendered only when the server passes a site key (TURNSTILE_SITE_KEY). The script is added
 * by this component, which the page CSP trusts through 'strict-dynamic'; proxy.ts also allows
 * Cloudflare's frame then. The token it produces is single-use and checked by the backend
 * (TURNSTILE_SECRET_KEY): after a failed submit, change the widget's `key` so it mounts again
 * and solves a fresh one.
 */
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { TURNSTILE_ORIGIN } from "@/lib/csp";

export const TURNSTILE_SCRIPT = `${TURNSTILE_ORIGIN}/turnstile/v0/api.js?render=explicit`;

interface TurnstileApi {
  render(container: HTMLElement, options: Record<string, unknown>): string;
  remove(widgetId: string): void;
}

declare global {
  interface Window {
    turnstile?: TurnstileApi;
  }
}

// Languages Turnstile has; the others (uz) use "auto" (the browser's language).
const WIDGET_LANGUAGES = new Set(["en", "ko", "ru"]);

let loading: Promise<TurnstileApi> | null = null;

/** Load the script once per page; resolves when window.turnstile is ready. */
export function loadTurnstile(): Promise<TurnstileApi> {
  if (typeof window !== "undefined" && window.turnstile) return Promise.resolve(window.turnstile);
  loading ??= new Promise<TurnstileApi>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = TURNSTILE_SCRIPT;
    script.async = true;
    script.onload = () => (window.turnstile ? resolve(window.turnstile) : reject(new Error("turnstile missing")));
    script.onerror = () => {
      loading = null;
      reject(new Error("turnstile failed to load"));
    };
    document.head.appendChild(script);
  });
  return loading;
}

interface Props {
  siteKey: string;
  /** Checked by the backend: a token solved for one form doesn't work on the other. */
  action: "register" | "access_request" | "forgot_password";
  onToken: (token: string | null) => void;
}

export function Turnstile({ siteKey, action, onToken }: Props) {
  const t = useTranslations("auth");
  const locale = useLocale();
  const container = useRef<HTMLDivElement>(null);
  const widget = useRef<string | null>(null);
  const callback = useRef(onToken);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    callback.current = onToken;
  });

  useEffect(() => {
    let cancelled = false;
    loadTurnstile()
      .then((api) => {
        if (cancelled || !container.current) return;
        widget.current = api.render(container.current, {
          sitekey: siteKey,
          action,
          language: WIDGET_LANGUAGES.has(locale) ? locale : "auto",
          theme: "auto",
          callback: (token: string) => callback.current(token),
          "expired-callback": () => callback.current(null),
          "error-callback": () => callback.current(null),
        });
      })
      .catch(() => {
        if (!cancelled) setFailed(true);
      });
    return () => {
      cancelled = true;
      if (widget.current && window.turnstile) window.turnstile.remove(widget.current);
      widget.current = null;
    };
  }, [siteKey, action, locale]);

  return (
    <div>
      <div ref={container} data-testid="turnstile" className="min-h-[65px]" />
      {failed && (
        <p role="alert" className="text-sm text-red-700 dark:text-red-300">
          {t("captchaLoadFailed")}
        </p>
      )}
    </div>
  );
}
