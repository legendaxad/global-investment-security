"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";

import { PasswordInput } from "@/components/password-input";
import { Button, Card, ErrorBox, Field, Notice, describedBy } from "@/components/ui";
import { request } from "@/lib/api";
import { passwordResetSchema, resetTokenFromHash } from "@/lib/schemas";
import { zodResolver } from "@/lib/zod-resolver";

export function ResetPasswordForm() {
  const t = useTranslations("auth");
  const router = useRouter();
  // undefined = not read yet (server render), null = missing or malformed.
  const [token, setToken] = useState<string | null | undefined>(undefined);
  const [error, setError] = useState<unknown>(null);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({ resolver: zodResolver(passwordResetSchema), defaultValues: { password: "", confirm: "" } });

  useEffect(() => {
    const found = resetTokenFromHash(window.location.hash);
    // Drop the token from the address bar and history once it is in memory.
    if (window.location.hash) window.history.replaceState(null, "", window.location.pathname);
    // The fragment only exists in the browser, so it can't be read during the server render.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setToken(found);
  }, []);

  const onSubmit = handleSubmit(async ({ password }) => {
    if (!token) return;
    setError(null);
    try {
      await request("/api/auth/password-reset", { method: "POST", body: { token, password } });
      router.push("/login?reset=1");
    } catch (e) {
      setError(e);
    }
  });

  return (
    <Card>
      <h1 className="text-3xl font-semibold tracking-tight text-balance text-slate-900 dark:text-white">{t("resetTitle")}</h1>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{t("resetSubtitle")}</p>
      {token === null && (
        <div className="mt-4">
          <Notice>{t("resetMissing")}</Notice>
        </div>
      )}
      {error !== null && (
        <div className="mt-4">
          <ErrorBox error={error} />
        </div>
      )}
      {token && (
        <form onSubmit={onSubmit} noValidate className="mt-4 space-y-4">
          <Field id="password" label={t("newPassword")} hint={t("passwordHint")} error={errors.password?.message}>
            <PasswordInput {...register("password")} {...describedBy("password", errors.password?.message, true)} autoComplete="new-password" />
          </Field>
          <Field id="confirm" label={t("confirmPassword")} error={errors.confirm?.message}>
            <PasswordInput {...register("confirm")} {...describedBy("confirm", errors.confirm?.message)} autoComplete="new-password" />
          </Field>
          <Button type="submit" className="w-full" loading={isSubmitting}>
            {isSubmitting ? t("resetting") : t("resetButton")}
          </Button>
        </form>
      )}
      <p className="mt-5 text-center text-sm">
        <Link href="/login" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
          {t("loginLink")}
        </Link>
      </p>
    </Card>
  );
}
