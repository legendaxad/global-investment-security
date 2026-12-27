/** Class name helpers. Not a client module, so server components can call them too. */
export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(" ");
}

export type Variant = "primary" | "secondary" | "ghost" | "danger";

const VARIANTS: Record<Variant, string> = {
  primary: "btn-primary",
  secondary: "btn-secondary text-slate-800 dark:text-slate-100",
  ghost: "text-slate-700 hover:bg-slate-500/12 dark:text-slate-200",
  danger: "border border-red-500/50 bg-red-500/8 text-red-700 hover:bg-red-500/16 dark:text-red-300",
};

/** The look of a button, for links that act as one. */
export function buttonClass(variant: Variant = "primary", size: "sm" | "md" | "lg" = "md"): string {
  return cx(
    "btn inline-flex items-center justify-center gap-2 font-medium disabled:cursor-not-allowed disabled:opacity-60",
    { sm: "min-h-9 px-3 text-sm", md: "min-h-11 px-4 text-sm", lg: "min-h-13 px-6 text-base" }[size],
    VARIANTS[variant],
  );
}
