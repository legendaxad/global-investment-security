"use client";

import { useMutation, useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { Check, Copy, Lock, QrCode, Share2, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { createContext, useContext, useEffect, useId, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";

import { PasswordInput } from "@/components/password-input";
import { QrImage } from "@/components/qr";
import { Button, Card, ErrorBox, Field, Input, LoadingRows, Notice, PageTitle, cx, describedBy } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { levelClasses, safeAdminNext, type AdminSession, type Level } from "@/lib/admin";
import { useCountdown } from "@/lib/hooks";
import { adminUnlockSchema } from "@/lib/schemas";
import { zodResolver } from "@/lib/zod-resolver";

export const sessionKey = ["admin", "session"] as const;

const TABS = [
  { href: "/admin", key: "tabStatus" },
  { href: "/admin/invites", key: "tabInvites" },
  { href: "/admin/requests", key: "tabRequests" },
  { href: "/admin/users", key: "tabUsers" },
  { href: "/admin/reports", key: "tabReports" },
  { href: "/admin/audit", key: "tabAudit" },
] as const;

/** With REGISTRATION_MODE=open nobody needs an invite, so the tab is hidden (the page and the
 * invites themselves still work: a link with ?invite= is still accepted and marked as used). */
export function visibleTabs(mode: string | undefined, pathname: string) {
  return TABS.filter(({ href }) => href !== "/admin/invites" || mode !== "open" || pathname === href);
}

const LockedContext = createContext<() => void>(() => {});

/**
 * A query against /admin/*. If the admin session ran out meanwhile (403 admin_password_required),
 * the shell re-reads the session and shows the password form (or sends you to /admin).
 */
export function useAdminQuery<T>(key: QueryKey, path: string, query?: Record<string, string | number>, refetchInterval?: number) {
  const onLocked = useContext(LockedContext);
  const result = useQuery({
    queryKey: [...key, query ?? {}],
    queryFn: () => api<T>(path, { query }),
    retry: false,
    refetchInterval,
  });
  useEffect(() => {
    if (result.error instanceof ApiError && result.error.code === "admin_password_required") onLocked();
  }, [result.error, onLocked]);
  return result;
}

export function useOnLocked(): () => void {
  return useContext(LockedContext);
}

export function AdminShell({ children }: { children: ReactNode }) {
  const t = useTranslations("admin");
  const pathname = usePathname();
  const router = useRouter();
  const queryClient = useQueryClient();
  const session = useQuery({ queryKey: sessionKey, queryFn: () => api<AdminSession>("admin/session"), retry: false });
  const deadline = session.data?.expires_at ? Date.parse(session.data.expires_at) : null;
  const left = useCountdown(deadline);
  const onLocked = () => void queryClient.invalidateQueries({ queryKey: sessionKey });

  const unlocked = session.data?.unlocked === true;
  const expired = unlocked && deadline !== null && left === 0;
  useEffect(() => {
    if (expired) onLocked();
  });
  // Locked on a sub-page: the password form lives on /admin only.
  const needsForm = session.data !== undefined && (!unlocked || expired);
  useEffect(() => {
    if (needsForm && pathname !== "/admin") router.replace(`/admin?next=${encodeURIComponent(pathname)}`);
  }, [needsForm, pathname, router]);

  const lock = useMutation({
    mutationFn: () => api<void>("admin/session", { method: "DELETE" }),
    onSettled: () => {
      queryClient.removeQueries({ queryKey: ["admin"] });
      router.replace("/admin");
    },
  });

  if (session.isPending) return <LoadingRows rows={4} />;
  if (session.isError) return <ErrorBox error={session.error} onRetry={() => void session.refetch()} />;
  const state = session.data;

  if (!state.two_factor_enabled) {
    return (
      <Gate title={t("title")}>
        <Notice>
          {t("need2fa")}{" "}
          <Link href="/settings" className="font-medium underline">
            {t("open2faSettings")}
          </Link>
        </Notice>
      </Gate>
    );
  }
  if (state.locked_seconds > 0) {
    return (
      <Gate title={t("title")}>
        <div role="alert" className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/50 dark:text-red-200">
          <ShieldAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t("lockedOut", { minutes: Math.ceil(state.locked_seconds / 60) })}
        </div>
      </Gate>
    );
  }
  if (!state.password_set) {
    return (
      <Gate title={t("title")}>
        <Notice>{t("passwordNotSet")}</Notice>
      </Gate>
    );
  }
  if (needsForm) {
    if (pathname !== "/admin") return <LoadingRows rows={2} />;
    return (
      <Gate title={t("title")}>
        <UnlockForm minutes={state.session_minutes} />
      </Gate>
    );
  }

  return (
    <LockedContext.Provider value={onLocked}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <nav aria-label={t("sections")} className="-mx-1 flex max-w-full gap-1 overflow-x-auto px-1 pb-1">
          {visibleTabs(state.registration_mode, pathname).map(({ href, key }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                className={cx(
                  "whitespace-nowrap rounded-full px-3 py-1.5 text-sm font-medium",
                  active
                    ? "bg-brand-600 text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700",
                )}
              >
                {t(key)}
              </Link>
            );
          })}
        </nav>
        <div className="flex items-center gap-2 text-sm text-slate-600 dark:text-slate-400">
          <span className="tabular" data-testid="admin-time-left">
            {t("timeLeft", { minutes: Math.floor(left / 60), seconds: String(left % 60).padStart(2, "0") })}
          </span>
          <Button size="sm" variant="secondary" onClick={() => lock.mutate()} loading={lock.isPending}>
            <Lock className="size-4" aria-hidden />
            {t("lock")}
          </Button>
        </div>
      </div>
      {children}
    </LockedContext.Provider>
  );
}

function Gate({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-md">
      <PageTitle>{title}</PageTitle>
      <Card>{children}</Card>
    </div>
  );
}

function UnlockForm({ minutes }: { minutes: number }) {
  const t = useTranslations("admin");
  const ta = useTranslations("auth");
  const pwId = useId();
  const codeId = useId();
  const queryClient = useQueryClient();
  const router = useRouter();
  const next = safeAdminNext(useSearchParams().get("next"));
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm({ resolver: zodResolver(adminUnlockSchema), defaultValues: { password: "", code: "" } });
  const unlock = useMutation({
    mutationFn: (body: { password: string; code: string }) => api<AdminSession>("admin/session", { method: "POST", body }),
    onSuccess: (state) => {
      queryClient.setQueryData(sessionKey, state);
      if (next !== "/admin") router.replace(next);
    },
    onError: () => reset({ password: "", code: "" }),
  });
  return (
    <form onSubmit={handleSubmit((v) => unlock.mutate(v))} noValidate className="space-y-4" aria-describedby={`${pwId}-intro`}>
      <p id={`${pwId}-intro`} className="text-sm text-slate-600 dark:text-slate-400">
        {t("unlockIntro", { minutes })}
      </p>
      <Field id={pwId} label={t("adminPassword")} error={errors.password?.message}>
        <PasswordInput {...register("password")} {...describedBy(pwId, errors.password?.message)} autoComplete="off" />
      </Field>
      <Field id={codeId} label={ta("code")} error={errors.code?.message}>
        <Input
          {...register("code")}
          {...describedBy(codeId, errors.code?.message)}
          inputMode="numeric"
          autoComplete="one-time-code"
          maxLength={6}
          placeholder="123456"
          className="tabular max-w-40 tracking-widest"
        />
      </Field>
      {unlock.isError && <ErrorBox error={unlock.error} />}
      <Button type="submit" loading={unlock.isPending} className="w-full sm:w-auto">
        {unlock.isPending ? ta("verifying") : t("unlock")}
      </Button>
    </form>
  );
}

// --- small shared pieces ------------------------------------------------------------------

export function LevelDot({ level, label }: { level: Level; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={cx("inline-block size-2.5 rounded-full", levelClasses(level).dot)} aria-hidden />
      <span className={cx("text-sm font-medium", levelClasses(level).text)}>{label}</span>
    </span>
  );
}

/** A sign-up link with Copy, Share (Web Share API, on phones) and a QR code. */
export function LinkActions({ link, code }: { link: string; code: string }) {
  const t = useTranslations("admin");
  const tc = useTranslations("common");
  const [copied, setCopied] = useState(false);
  const [qr, setQr] = useState(false);
  const canShare = typeof navigator !== "undefined" && typeof navigator.share === "function";
  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }
  return (
    <div className="space-y-2" data-testid="invite-link">
      <code className="block break-all rounded-md bg-slate-100 px-2 py-1.5 font-mono text-xs select-all dark:bg-slate-800">{link}</code>
      <p className="text-xs text-slate-500 dark:text-slate-400">
        {t("code")}: <span className="font-mono select-all" data-testid="invite-code">{code}</span>
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" onClick={() => void copy()}>
          {copied ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
          {copied ? tc("copied") : tc("copy")}
        </Button>
        {canShare && (
          <Button size="sm" variant="secondary" onClick={() => void navigator.share({ title: t("shareTitle"), text: t("shareText"), url: link }).catch(() => {})}>
            <Share2 className="size-4" aria-hidden />
            {t("share")}
          </Button>
        )}
        <Button size="sm" variant="ghost" aria-expanded={qr} onClick={() => setQr(!qr)}>
          <QrCode className="size-4" aria-hidden />
          {t("qr")}
        </Button>
      </div>
      {qr && <QrImage text={link} alt={t("qrAlt")} size={176} />}
    </div>
  );
}

/** "Are you sure?" inline, instead of a browser dialog (works the same on phones). */
export function ConfirmButton({
  label,
  confirmLabel,
  onConfirm,
  pending,
  variant = "danger",
}: {
  label: string;
  confirmLabel: string;
  onConfirm: () => void;
  pending?: boolean;
  variant?: "danger" | "secondary";
}) {
  const tc = useTranslations("common");
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <Button size="sm" variant={variant} onClick={() => setAsking(true)}>
        {label}
      </Button>
    );
  }
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <Button size="sm" variant="danger" loading={pending} onClick={() => { onConfirm(); setAsking(false); }}>
        {confirmLabel}
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>
        {tc("cancel")}
      </Button>
    </span>
  );
}
