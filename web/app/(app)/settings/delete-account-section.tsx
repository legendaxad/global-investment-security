"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";

import { PasswordInput } from "@/components/password-input";
import { Button, ErrorBox, Field, Input, describedBy } from "@/components/ui";
import { api, request } from "@/lib/api";
import { deleteAccountSchema } from "@/lib/schemas";
import type { User } from "@/lib/types";
import { zodResolver } from "@/lib/zod-resolver";

/** Settings → Danger zone: delete the account after confirming the password (and 2FA code). */
export function DeleteAccountSection({ user }: { user: User }) {
  const t = useTranslations("settings");
  const tc = useTranslations("common");
  const ta = useTranslations("auth");
  const uid = useId();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const {
    register,
    handleSubmit,
    reset,
    setError,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(deleteAccountSchema),
    defaultValues: { password: "", code: "", confirm: false as unknown as true },
  });

  const remove = useMutation({
    mutationFn: async (body: { password: string; code: string }) => {
      await api("users/me/delete", { method: "POST", body: { password: body.password, code: body.code || null } });
    },
    onSuccess: async () => {
      // The backend already revoked every session; this clears our cookies.
      try {
        await request("/api/auth/logout", { method: "POST" });
      } finally {
        queryClient.clear();
        router.replace("/");
        router.refresh();
      }
    },
  });

  if (!open) {
    return (
      <div className="space-y-3">
        <p className="text-sm text-slate-600 dark:text-slate-400">{t("deleteIntro")}</p>
        <Button variant="danger" onClick={() => setOpen(true)}>
          {t("deleteAccount")}
        </Button>
      </div>
    );
  }

  return (
    <form
      noValidate
      className="space-y-3"
      onSubmit={handleSubmit((v) => {
        if (user.is_2fa_enabled && !v.code) {
          setError("code", { message: "validation.required" });
          return;
        }
        remove.mutate(v);
      })}
    >
      <p className="font-medium text-red-700 dark:text-red-300">{t("deleteTitle")}</p>
      <ul className="list-disc space-y-1 pl-5 text-sm text-slate-600 dark:text-slate-400">
        <li>{t("deleteWhat1")}</li>
        <li>{t("deleteWhat2")}</li>
        <li>{t("deleteWhat3")}</li>
      </ul>
      <Field id={`${uid}-pw`} label={ta("password")} error={errors.password?.message}>
        <PasswordInput {...register("password")} {...describedBy(`${uid}-pw`, errors.password?.message)} autoComplete="current-password" />
      </Field>
      {user.is_2fa_enabled && (
        <Field id={`${uid}-code`} label={ta("code")} error={errors.code?.message}>
          <Input {...register("code")} {...describedBy(`${uid}-code`, errors.code?.message)} autoComplete="one-time-code" maxLength={9} className="tabular max-w-40 tracking-widest" />
        </Field>
      )}
      <label className="flex items-start gap-2 text-sm">
        <input type="checkbox" className="mt-0.5 size-4" {...register("confirm")} aria-invalid={errors.confirm ? true : undefined} />
        <span>{t("deleteConfirmCheck")}</span>
      </label>
      {errors.confirm && <p role="alert" className="text-sm text-red-700 dark:text-red-300">{t("deleteConfirmRequired")}</p>}
      {remove.isError && <ErrorBox error={remove.error} />}
      <div className="flex gap-2">
        <Button type="submit" variant="danger" loading={remove.isPending}>
          {t("deleteForever")}
        </Button>
        <Button
          variant="ghost"
          onClick={() => {
            reset();
            setOpen(false);
          }}
        >
          {tc("cancel")}
        </Button>
      </div>
    </form>
  );
}
