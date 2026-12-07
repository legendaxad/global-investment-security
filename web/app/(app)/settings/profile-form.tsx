"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useMemo } from "react";
import { useForm } from "react-hook-form";

import { Button, ErrorBox, Field, Input, Notice, Select, describedBy } from "@/components/ui";
import { api } from "@/lib/api";
import { meKey } from "@/lib/hooks";
import { LOCALE_NAMES, LOCALES } from "@/lib/locales";
import { profileSchema } from "@/lib/schemas";
import type { User } from "@/lib/types";
import { zodResolver } from "@/lib/zod-resolver";

function timeZones(current: string): string[] {
  let zones: string[] = [];
  try {
    zones = Intl.supportedValuesOf("timeZone");
  } catch {
    zones = [];
  }
  return Array.from(new Set(["UTC", current, ...zones])).sort();
}

export function ProfileForm({ user }: { user: User }) {
  const t = useTranslations("settings");
  const ta = useTranslations("auth");
  const tc = useTranslations("common");
  const router = useRouter();
  const queryClient = useQueryClient();
  const zones = useMemo(() => timeZones(user.timezone), [user.timezone]);
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors, isDirty },
  } = useForm({
    resolver: zodResolver(profileSchema),
    defaultValues: { display_name: user.display_name, language: user.language, timezone: user.timezone },
  });

  const save = useMutation({
    mutationFn: (body: { display_name: string; language: string; timezone: string }) => api<User>("users/me", { method: "PATCH", body }),
    onSuccess: (updated) => {
      queryClient.setQueryData(meKey, updated);
      reset({ display_name: updated.display_name, language: updated.language, timezone: updated.timezone });
      // The BFF updated the language cookie: re-render server parts in the new language.
      if (updated.language !== user.language) router.refresh();
    },
  });

  return (
    <form onSubmit={handleSubmit((v) => save.mutate(v))} noValidate className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <Field id="pf-email" label={t("email")}>
          <Input id="pf-email" value={user.email} readOnly disabled />
        </Field>
        <Field id="pf-name" label={ta("displayName")} error={errors.display_name?.message}>
          <Input {...register("display_name")} {...describedBy("pf-name", errors.display_name?.message)} maxLength={60} autoComplete="nickname" />
        </Field>
        <Field id="pf-lang" label={t("language")} error={errors.language?.message}>
          <Select {...register("language")} {...describedBy("pf-lang", errors.language?.message)}>
            {LOCALES.map((l) => (
              <option key={l} value={l} lang={l}>
                {LOCALE_NAMES[l]}
              </option>
            ))}
          </Select>
        </Field>
        <Field id="pf-tz" label={t("timezone")} hint={t("timezoneHint")} error={errors.timezone?.message}>
          <Select {...register("timezone")} {...describedBy("pf-tz", errors.timezone?.message, true)}>
            {zones.map((z) => (
              <option key={z} value={z}>
                {z.replace(/_/g, " ")}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      {save.isError && <ErrorBox error={save.error} />}
      {save.isSuccess && !isDirty && <Notice kind="success">{t("saved")}</Notice>}
      <Button type="submit" loading={save.isPending} disabled={!isDirty}>
        {save.isPending ? tc("saving") : tc("save")}
      </Button>
    </form>
  );
}
