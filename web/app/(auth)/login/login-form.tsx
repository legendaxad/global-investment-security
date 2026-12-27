"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { PasswordInput } from "@/components/password-input";
import { Button, Card, ErrorBox, Field, Input, Notice, describedBy } from "@/components/ui";
import { request } from "@/lib/api";
import { loginSchema } from "@/lib/schemas";
import { zodResolver } from "@/lib/zod-resolver";

export function LoginForm({
  next,
  registered,
  sessionEnded,
  reset = false,
}: {
  next: string;
  registered: boolean;
  sessionEnded: boolean;
  /** Back from /reset-password with a new password. */
  reset?: boolean;
}) {
  const t = useTranslations("auth");
  const router = useRouter();
  const [error, setError] = useState<unknown>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({ resolver: zodResolver(loginSchema), defaultValues: { email: "", password: "" } });

  const onSubmit = handleSubmit(async (values) => {
    setError(null);
    try {
      const result = await request<{ ok?: boolean; mfa_required?: boolean }>("/api/auth/login", { method: "POST", body: values });
      if (result.mfa_required) {
        router.push(`/login/2fa?next=${encodeURIComponent(next)}`);
        return;
      }
      // Full navigation: the server renders the app in the profile's language.
      window.location.assign(next);
    } catch (e) {
      setError(e);
    }
  });

  return (
    <Card>
      <h1 className="text-3xl font-semibold tracking-tight text-balance text-slate-900 dark:text-white">{t("loginTitle")}</h1>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{t("loginSubtitle")}</p>
      <div className="mt-4 space-y-3">
        {registered && <Notice kind="success">{t("registered")}</Notice>}
        {reset && <Notice kind="success">{t("resetDone")}</Notice>}
        {sessionEnded && !registered && !reset && <Notice>{t("sessionEnded")}</Notice>}
        {error !== null && <ErrorBox error={error} />}
      </div>
      <form onSubmit={onSubmit} noValidate className="mt-4 space-y-4">
        <Field id="email" label={t("email")} error={errors.email?.message}>
          <Input {...register("email")} {...describedBy("email", errors.email?.message)} type="email" autoComplete="email" inputMode="email" />
        </Field>
        <Field id="password" label={t("password")} error={errors.password?.message}>
          <PasswordInput {...register("password")} {...describedBy("password", errors.password?.message)} autoComplete="current-password" />
        </Field>
        <p className="-mt-2 text-right text-sm">
          <Link href="/forgot-password" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
            {t("forgotLink")}
          </Link>
        </p>
        <Button type="submit" className="w-full" loading={isSubmitting}>
          {isSubmitting ? t("loggingIn") : t("loginButton")}
        </Button>
      </form>
      <p className="mt-5 text-center text-sm text-slate-600 dark:text-slate-400">
        {t("noAccount")}{" "}
        <Link href="/register" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
          {t("registerLink")}
        </Link>
      </p>
    </Card>
  );
}
