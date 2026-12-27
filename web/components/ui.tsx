"use client";

import { AlertCircle, CheckCircle2, Info, Loader2 } from "lucide-react";
import { useTranslations } from "next-intl";
import type { ComponentProps, KeyboardEvent, ReactNode } from "react";

import { buttonClass, cx, type Variant } from "@/lib/classes";
import { errorKey } from "@/lib/errors";

export { buttonClass, cx };

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  className,
  children,
  disabled,
  ...props
}: ComponentProps<"button"> & { variant?: Variant; size?: "sm" | "md"; loading?: boolean }) {
  return (
    <button
      type="button"
      {...props}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={cx(buttonClass(variant, size), className)}
    >
      {loading && <Loader2 className="size-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export const inputClass =
  "field block w-full min-h-11 px-3 py-2 text-base text-slate-900 placeholder:text-slate-500 sm:text-sm dark:text-slate-100 dark:placeholder:text-slate-400";

export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input {...props} className={cx(inputClass, className)} />;
}

export function Select({ className, children, ...props }: ComponentProps<"select">) {
  return (
    <select {...props} className={cx(inputClass, "pr-8", className)}>
      {children}
    </select>
  );
}

/** Label + control + hint + translated error, wired with aria attributes. */
export function Field({
  id,
  label,
  hint,
  error,
  children,
  className,
}: {
  id: string;
  label: ReactNode;
  hint?: ReactNode;
  error?: string;
  children: ReactNode;
  className?: string;
}) {
  const t = useTranslations();
  return (
    <div className={cx("space-y-1.5", className)}>
      <label htmlFor={id} className="block text-sm font-medium text-slate-800 dark:text-slate-200">
        {label}
      </label>
      {children}
      {hint && !error && (
        <p id={`${id}-hint`} className="text-xs text-slate-600 dark:text-slate-400">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} role="alert" className="text-sm text-red-700 dark:text-red-400">
          {t(error as never)}
        </p>
      )}
    </div>
  );
}

/** aria props for a control inside <Field>. */
export function describedBy(id: string, error?: string, hint?: boolean) {
  return {
    id,
    "aria-invalid": error ? true : undefined,
    "aria-describedby": error ? `${id}-error` : hint ? `${id}-hint` : undefined,
  } as const;
}

export function Card({ className, children, ...props }: ComponentProps<"section">) {
  return (
    <section
      {...props}
      className={cx("panel p-4 sm:p-5", className)}
    >
      {children}
    </section>
  );
}

export function CardTitle({ children, action, id }: { children: ReactNode; action?: ReactNode; id?: string }) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3">
      <h2 id={id} className="text-base font-semibold tracking-tight text-slate-900 dark:text-white">
        {children}
      </h2>
      {action}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cx("skeleton rounded-md", className)} />;
}

export function LoadingRows({ rows = 3, label }: { rows?: number; label?: string }) {
  const t = useTranslations("common");
  return (
    <div role="status" aria-label={label ?? t("loading")} className="space-y-3">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className={cx("h-10", i % 3 === 2 ? "w-4/5" : "w-full")} />
      ))}
      <span className="sr-only">{label ?? t("loading")}</span>
    </div>
  );
}

export function EmptyState({ icon, title, children }: { icon?: ReactNode; title: ReactNode; children?: ReactNode }) {
  return (
    <div className="arrive flex flex-col items-center gap-2 rounded-lg px-4 py-10 text-center">
      {icon && (
        <div className="btn mb-2 flex size-14 items-center justify-center border border-brand-500/35 bg-brand-500/10 text-brand-600 dark:text-brand-100">
          {icon}
        </div>
      )}
      <p className="font-medium text-slate-700 dark:text-slate-200">{title}</p>
      {children && <div className="text-sm text-slate-600 dark:text-slate-400">{children}</div>}
    </div>
  );
}

/** A translated error for a failed request, with an optional retry. */
export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const t = useTranslations();
  return (
    <div role="alert" className="arrive flex flex-wrap items-center gap-3 rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2.5 text-sm text-red-800 dark:text-red-200">
      <AlertCircle className="size-4 shrink-0" aria-hidden />
      <span className="flex-1">{t(errorKey(error) as never)}</span>
      {onRetry && (
        <Button size="sm" variant="secondary" onClick={onRetry}>
          {t("common.retry")}
        </Button>
      )}
    </div>
  );
}

export function Notice({ kind = "info", children }: { kind?: "info" | "success"; children: ReactNode }) {
  const Icon = kind === "success" ? CheckCircle2 : Info;
  return (
    <div
      role="status"
      className={cx(
        "arrive flex items-start gap-2 rounded-lg border px-3 py-2.5 text-sm",
        kind === "success"
          ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-900 dark:text-emerald-200"
          : "border-brand-500/40 bg-brand-500/10 text-brand-700 dark:text-brand-100",
      )}
    >
      <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
      <div>{children}</div>
    </div>
  );
}

export function PageTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <h1 className="text-3xl font-semibold tracking-tight text-balance text-slate-900 sm:text-4xl dark:text-white">{children}</h1>
      {action}
    </div>
  );
}

/** A label with its figure, for use inside a <dl>. */
export function Stat({ label, children, testId, plain }: { label: ReactNode; children: ReactNode; testId?: string; /** Words rather than a figure. */ plain?: boolean }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-slate-600 dark:text-slate-400">{label}</dt>
      <dd
        data-testid={testId}
        className={cx("mt-0.5 text-sm font-medium [overflow-wrap:anywhere] text-slate-900 dark:text-white", !plain && "tabular")}
      >
        {children}
      </dd>
    </div>
  );
}

/** A month and day as a small plate, for lists of dates. */
export const dateChipClass =
  "flex w-12 shrink-0 flex-col items-center rounded-md border border-brand-500/35 bg-brand-500/10 py-1 text-brand-700 dark:text-brand-100";

export const linkClass = "text-sm font-medium text-brand-700 hover:underline dark:text-brand-100";

/** One of a few choices: chart range, time window. Arrow keys move between them, as in any radio group. */
export function Segments<T extends string | number>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: ReadonlyArray<readonly [T, ReactNode]>;
  onChange: (value: T) => void;
}) {
  function onKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    const index = (options.findIndex(([key]) => key === value) + step + options.length) % options.length;
    onChange(options[index]![0]);
    e.currentTarget.querySelectorAll<HTMLButtonElement>("[role=radio]")[index]?.focus();
  }
  return (
    <div role="radiogroup" aria-label={label} className="segments" onKeyDown={onKeyDown}>
      {options.map(([key, text]) => (
        <button
          key={key}
          type="button"
          role="radio"
          aria-checked={value === key}
          tabIndex={value === key ? 0 : -1}
          onClick={() => onChange(key)}
          className="segment min-h-9 min-w-11 px-2.5 text-sm font-medium"
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** Filters shown as pressed buttons: what a list below shows. */
export function Tabs<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: ReadonlyArray<readonly [T, ReactNode]>;
  onChange: (value: T) => void;
}) {
  return (
    <div role="group" aria-label={label} className="segments">
      {options.map(([key, text]) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className="segment min-h-9 px-3.5 text-sm font-medium"
        >
          {text}
        </button>
      ))}
    </div>
  );
}
