"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { PasswordInput } from "@/components/password-input";
import { Turnstile } from "@/components/turnstile";
import { Button, Card, ErrorBox, Field, Input, describedBy } from "@/components/ui";
import { request } from "@/lib/api";
import { inviteRegisterSchema, registerSchema } from "@/lib/schemas";
import { zodResolver } from "@/lib/zod-resolver";

export type RegistrationMode = "open" | "invite";

export function RegisterForm({
  mode = "open",
  initialInvite = "",
  siteKey = null,
}: {
  mode?: RegistrationMode;
  initialInvite?: string;
  /** TURNSTILE_SITE_KEY; null in development, where the backend skips the check too. */
  siteKey?: string | null;
}) {
  const invite = mode === "invite";
  const t = useTranslations("auth");
  const locale = useLocale();
  const router = useRouter();
  const [error, setError] = useState<unknown>(null);
  const [captcha, setCaptcha] = useState<string | null>(null);
  // Bumped after a failed submit: the widget mounts again for a fresh, single-use token.
  const [captchaRound, setCaptchaRound] = useState(0);
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(invite ? inviteRegisterSchema : registerSchema),
    defaultValues: { email: "", display_name: "", password: "", confirm: "", invite_code: initialInvite },
  });

  const onSubmit = handleSubmit(async ({ email, display_name, password, invite_code }) => {
    setError(null);
    // Open sign-up still sends a code that came in a link, so the invite shows as used.
    const body = {
      email,
      display_name,
      password,
      language: locale,
      ...(invite_code ? { invite_code } : {}),
      ...(captcha ? { captcha_token: captcha } : {}),
    };
    try {
      await request("/api/auth/register", { method: "POST", body });
      router.push("/login?registered=1");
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
      <h1 className="text-3xl font-semibold tracking-tight text-balance text-slate-900 dark:text-white">{t("registerTitle")}</h1>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{t("registerSubtitle")}</p>
      {error !== null && (
        <div className="mt-4">
          <ErrorBox error={error} />
        </div>
      )}
      <form onSubmit={onSubmit} noValidate className="mt-4 space-y-4">
        {invite && (
          <Field id="invite_code" label={t("inviteCode")} hint={t("inviteHint")} error={errors.invite_code?.message}>
            <Input
              {...register("invite_code")}
              {...describedBy("invite_code", errors.invite_code?.message, true)}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              maxLength={40}
              placeholder="XXXX-XXXX-XXXX-XXXX"
            />
          </Field>
        )}
        {invite && !initialInvite && (
          <p className="text-sm text-slate-600 dark:text-slate-400">
            {t("noInvite")}{" "}
            <Link href="/request-access" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
              {t("requestAccess")}
            </Link>
          </p>
        )}
        <Field id="email" label={t("email")} error={errors.email?.message}>
          <Input {...register("email")} {...describedBy("email", errors.email?.message)} type="email" autoComplete="email" inputMode="email" />
        </Field>
        <Field id="display_name" label={t("displayName")} error={errors.display_name?.message}>
          <Input {...register("display_name")} {...describedBy("display_name", errors.display_name?.message)} autoComplete="nickname" maxLength={60} />
        </Field>
        <Field id="password" label={t("password")} hint={t("passwordHint")} error={errors.password?.message}>
          <PasswordInput {...register("password")} {...describedBy("password", errors.password?.message, true)} autoComplete="new-password" />
        </Field>
        <Field id="confirm" label={t("confirmPassword")} error={errors.confirm?.message}>
          <PasswordInput {...register("confirm")} {...describedBy("confirm", errors.confirm?.message)} autoComplete="new-password" />
        </Field>
        {siteKey && <Turnstile key={captchaRound} siteKey={siteKey} action="register" onToken={setCaptcha} />}
        <Button type="submit" className="w-full" loading={isSubmitting} disabled={Boolean(siteKey) && !captcha}>
          {isSubmitting ? t("registering") : t("registerButton")}
        </Button>
      </form>
      <p className="mt-5 text-center text-sm text-slate-600 dark:text-slate-400">
        {t("haveAccount")}{" "}
        <Link href="/login" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
          {t("loginLink")}
        </Link>
      </p>
    </Card>
  );
}
