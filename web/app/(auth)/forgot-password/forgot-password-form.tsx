"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Turnstile } from "@/components/turnstile";
import { Button, Card, ErrorBox, Field, Input, Notice, describedBy } from "@/components/ui";
import { request } from "@/lib/api";
import { forgotPasswordSchema } from "@/lib/schemas";
import { zodResolver } from "@/lib/zod-resolver";

/** Self-service reset: the link goes to the account's linked Telegram chat, never to this page.
 * The answer is the same whether or not the email has an account (no enumeration). */
export function ForgotPasswordForm({ siteKey = null }: { siteKey?: string | null }) {
  const t = useTranslations("auth");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [captcha, setCaptcha] = useState<string | null>(null);
  const [captchaRound, setCaptchaRound] = useState(0);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({ resolver: zodResolver(forgotPasswordSchema), defaultValues: { email: "" } });

  const onSubmit = handleSubmit(async ({ email }) => {
    setError(null);
    try {
      await request("/api/auth/forgot-password", { method: "POST", body: { email, ...(captcha ? { captcha_token: captcha } : {}) } });
      setSent(true);
    } catch (e) {
      setError(e);
      if (siteKey) {
        setCaptcha(null);
        setCaptchaRound((n) => n + 1);
      }
    }
  });

  return (
    <Card>
      <h1 className="text-3xl font-semibold tracking-tight text-balance text-slate-900 dark:text-white">{t("forgotTitle")}</h1>
      {sent ? (
        <div className="mt-4 space-y-3">
          <Notice kind="success">{t("forgotDone")}</Notice>
          <p className="text-sm text-slate-600 dark:text-slate-400">{t("forgotNoTelegram")}</p>
        </div>
      ) : (
        <>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{t("forgotSubtitle")}</p>
          {error !== null && (
            <div className="mt-4">
              <ErrorBox error={error} />
            </div>
          )}
          <form onSubmit={onSubmit} noValidate className="mt-4 space-y-4">
            <Field id="forgot-email" label={t("email")} error={errors.email?.message}>
              <Input {...register("email")} {...describedBy("forgot-email", errors.email?.message)} type="email" autoComplete="email" inputMode="email" />
            </Field>
            {siteKey && <Turnstile key={captchaRound} siteKey={siteKey} action="forgot_password" onToken={setCaptcha} />}
            <Button type="submit" className="w-full" loading={isSubmitting} disabled={Boolean(siteKey) && !captcha}>
              {isSubmitting ? t("forgotSending") : t("forgotButton")}
            </Button>
          </form>
          <p className="mt-4 text-sm text-slate-600 dark:text-slate-400">{t("forgotNoTelegram")}</p>
        </>
      )}
      <p className="mt-5 text-center text-sm">
        <Link href="/login" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
          {t("backToLogin")}
        </Link>
      </p>
    </Card>
  );
}
