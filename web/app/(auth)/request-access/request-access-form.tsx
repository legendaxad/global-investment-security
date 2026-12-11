"use client";

import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";

import { Turnstile } from "@/components/turnstile";
import { Button, Card, ErrorBox, Field, Input, Notice, Select, describedBy } from "@/components/ui";
import { request } from "@/lib/api";
import { LOCALES, type Locale } from "@/lib/locales";
import { accessRequestBody, accessRequestSchema } from "@/lib/schemas";
import { zodResolver } from "@/lib/zod-resolver";

const LANGUAGE_NAMES: Record<Locale, string> = { en: "English", uz: "O‘zbekcha", ko: "한국어", ru: "Русский" };

export function RequestAccessForm({ siteKey = null }: { siteKey?: string | null }) {
  const t = useTranslations("access");
  const ta = useTranslations("auth");
  const locale = useLocale() as Locale;
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [captcha, setCaptcha] = useState<string | null>(null);
  // Bumped after a failed submit: the widget mounts again for a fresh, single-use token.
  const [captchaRound, setCaptchaRound] = useState(0);
  const {
    register,
    handleSubmit,
    control,
    formState: { errors, isSubmitting },
  } = useForm({
    resolver: zodResolver(accessRequestSchema),
    defaultValues: { name: "", email: "", reason: "", telegram_username: "", language: locale, website: "" },
  });
  const reasonLength = useWatch({ control, name: "reason" }).length;

  const onSubmit = handleSubmit(async (values) => {
    setError(null);
    try {
      const body = { ...accessRequestBody(values), ...(captcha ? { captcha_token: captcha } : {}) };
      await request("/api/access-requests", { method: "POST", body });
      setSent(true);
    } catch (e) {
      setError(e);
      if (siteKey) {
        setCaptcha(null);
        setCaptchaRound((n) => n + 1);
      }
    }
  });

  if (sent) {
    return (
      <Card>
        <h1 className="text-2xl font-semibold text-slate-900 dark:text-white">{t("sentTitle")}</h1>
        <div className="mt-4">
          <Notice kind="success">{t("sentText")}</Notice>
        </div>
        <p className="mt-5 text-center text-sm">
          <Link href="/" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
            {t("home")}
          </Link>
        </p>
      </Card>
    );
  }

  return (
    <Card>
      <h1 className="text-2xl font-semibold text-slate-900 dark:text-white">{t("title")}</h1>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{t("subtitle")}</p>
      {error !== null && (
        <div className="mt-4">
          <ErrorBox error={error} />
        </div>
      )}
      <form onSubmit={onSubmit} noValidate className="mt-4 space-y-4">
        <Field id="ar-name" label={t("name")} error={errors.name?.message}>
          <Input {...register("name")} {...describedBy("ar-name", errors.name?.message)} autoComplete="name" maxLength={80} />
        </Field>
        <Field id="ar-email" label={ta("email")} error={errors.email?.message}>
          <Input {...register("email")} {...describedBy("ar-email", errors.email?.message)} type="email" autoComplete="email" inputMode="email" />
        </Field>
        <Field id="ar-reason" label={t("reason")} hint={t("reasonHint", { count: 500 - reasonLength })} error={errors.reason?.message}>
          <textarea
            {...register("reason")}
            {...describedBy("ar-reason", errors.reason?.message, true)}
            rows={4}
            maxLength={500}
            className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base text-slate-900 focus:border-brand-500 sm:text-sm dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 aria-[invalid=true]:border-red-500"
          />
        </Field>
        <Field id="ar-telegram" label={t("telegram")} hint={t("telegramHint")} error={errors.telegram_username?.message}>
          <Input {...register("telegram_username")} {...describedBy("ar-telegram", errors.telegram_username?.message, true)} autoComplete="off" placeholder="@username" maxLength={33} />
        </Field>
        <Field id="ar-language" label={t("language")}>
          <Select {...register("language")} id="ar-language">
            {LOCALES.map((l) => (
              <option key={l} value={l}>
                {LANGUAGE_NAMES[l]}
              </option>
            ))}
          </Select>
        </Field>
        {/* Honeypot: off-screen and skipped by keyboard and screen readers. */}
        <div aria-hidden="true" className="absolute -left-[10000px] h-px w-px overflow-hidden">
          <label htmlFor="ar-website">Website</label>
          <input {...register("website")} id="ar-website" tabIndex={-1} autoComplete="off" />
        </div>
        {siteKey && <Turnstile key={captchaRound} siteKey={siteKey} action="access_request" onToken={setCaptcha} />}
        <Button type="submit" className="w-full" loading={isSubmitting} disabled={Boolean(siteKey) && !captcha}>
          {t("send")}
        </Button>
      </form>
      <p className="mt-5 text-center text-sm text-slate-600 dark:text-slate-400">
        {ta("haveAccount")}{" "}
        <Link href="/login" className="font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100">
          {ta("loginLink")}
        </Link>
      </p>
    </Card>
  );
}
