"use client";

import Link from "next/link";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { useForm } from "react-hook-form";

import { Button, Card, ErrorBox, Field, Input, describedBy } from "@/components/ui";
import { ApiError, request } from "@/lib/api";
import { errorKey } from "@/lib/errors";
import { loginCodeSchema } from "@/lib/schemas";
import { zodResolver } from "@/lib/zod-resolver";

export function TwoFactorForm({ next }: { next: string }) {
  const t = useTranslations("auth");
  const [recovery, setRecovery] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const {
    register,
    handleSubmit,
    setFocus,
    reset,
    formState: { errors, isSubmitting },
  } = useForm({ resolver: zodResolver(loginCodeSchema), defaultValues: { code: "" } });

  const expired = error instanceof ApiError && errorKey(error) === "errors.mfa_expired";

  const onSubmit = handleSubmit(async ({ code }) => {
    setError(null);
    try {
      await request("/api/auth/2fa", { method: "POST", body: { code } });
      window.location.assign(next);
    } catch (e) {
      setError(e);
      reset({ code: "" });
      setFocus("code");
    }
  });

  return (
    <Card>
      <h1 className="text-2xl font-semibold text-slate-900 dark:text-white">{t("twofaTitle")}</h1>
      <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">{recovery ? t("twofaRecoverySubtitle") : t("twofaSubtitle")}</p>
      {error !== null && (
        <div className="mt-4">
          <ErrorBox error={error} />
        </div>
      )}
      {expired ? (
        <Link href={`/login?next=${encodeURIComponent(next)}`} className="mt-4 inline-flex min-h-11 items-center rounded-lg bg-brand-600 px-4 font-medium text-white">
          {t("startOver")}
        </Link>
      ) : (
        <form onSubmit={onSubmit} noValidate className="mt-4 space-y-4">
          <Field id="code" label={recovery ? t("recoveryCode") : t("code")} error={errors.code?.message}>
            <Input
              {...register("code")}
              {...describedBy("code", errors.code?.message)}
              key={recovery ? "recovery" : "totp"}
              autoComplete="one-time-code"
              inputMode={recovery ? "text" : "numeric"}
              autoCapitalize={recovery ? "characters" : "off"}
              maxLength={recovery ? 9 : 6}
              placeholder={recovery ? "XXXX-XXXX" : "123456"}
              className="tabular text-center text-lg tracking-widest"
              autoFocus
            />
          </Field>
          <Button type="submit" className="w-full" loading={isSubmitting}>
            {isSubmitting ? t("verifying") : t("verify")}
          </Button>
          <button
            type="button"
            className="w-full text-sm font-medium text-brand-700 underline-offset-2 hover:underline dark:text-brand-100"
            onClick={() => {
              setRecovery((v) => !v);
              setError(null);
              reset({ code: "" });
            }}
          >
            {recovery ? t("useApp") : t("useRecovery")}
          </button>
        </form>
      )}
    </Card>
  );
}
