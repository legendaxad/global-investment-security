"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId } from "react";
import { useForm, useWatch } from "react-hook-form";

import { api } from "@/lib/api";
import { useMe } from "@/lib/hooks";
import { alertSchema } from "@/lib/schemas";
import { ALERT_CONDITIONS, type Alert } from "@/lib/types";
import { zodResolver } from "@/lib/zod-resolver";

import { Button, ErrorBox, Field, Input, Notice, Select, describedBy } from "./ui";
import Link from "next/link";

/** Create an alert. With `symbol` set (stock page) the symbol field is fixed. */
export function AlertForm({ symbol, onCreated }: { symbol?: string; onCreated?: (alert: Alert) => void }) {
  const t = useTranslations("alerts");
  const uid = useId();
  const queryClient = useQueryClient();
  const { data: me } = useMe();
  const {
    register,
    handleSubmit,
    control,
    reset,
    formState: { errors },
  } = useForm({
    resolver: zodResolver(alertSchema),
    defaultValues: { symbol: symbol ?? "", condition: "price_above", threshold: "", cooldown_minutes: 60 as unknown as number },
  });
  const condition = useWatch({ control, name: "condition" });
  const pct = condition === "pct_change_up" || condition === "pct_change_down";

  const create = useMutation({
    mutationFn: (body: { symbol: string; condition: string; threshold: number; cooldown_minutes: number }) =>
      api<Alert>("alerts", { method: "POST", body: { ...body, threshold: String(body.threshold), channel: "telegram" } }),
    onSuccess: (alert) => {
      void queryClient.invalidateQueries({ queryKey: ["alerts"] });
      reset({ symbol: symbol ?? "", condition: alert.condition, threshold: "", cooldown_minutes: alert.cooldown_minutes as unknown as number });
      onCreated?.(alert);
    },
  });

  const f = (name: string) => `${uid}-${name}`;
  return (
    <form onSubmit={handleSubmit((v) => create.mutate(v))} noValidate className="space-y-4">
      {me && !me.telegram_linked && (
        <Notice>
          {t("telegramHint")}{" "}
          <Link href="/settings#telegram" className="font-medium underline">
            {t("linkTelegram")}
          </Link>
        </Notice>
      )}
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,13rem),1fr))] gap-4">
        {symbol ? (
          <input type="hidden" {...register("symbol")} />
        ) : (
          <Field id={f("symbol")} label={t("symbol")} error={errors.symbol?.message}>
            <Input
              {...register("symbol")}
              {...describedBy(f("symbol"), errors.symbol?.message)}
              autoCapitalize="characters"
              autoComplete="off"
              spellCheck={false}
              maxLength={16}
              placeholder="AAPL"
            />
          </Field>
        )}
        <Field id={f("condition")} label={t("condition")} error={errors.condition?.message}>
          <Select {...register("condition")} {...describedBy(f("condition"), errors.condition?.message)}>
            {ALERT_CONDITIONS.map((c) => (
              <option key={c} value={c}>
                {t(`cond.${c}`)}
              </option>
            ))}
          </Select>
        </Field>
        <Field id={f("threshold")} label={pct ? t("thresholdPct") : t("thresholdPrice")} error={errors.threshold?.message}>
          <Input
            {...register("threshold")}
            {...describedBy(f("threshold"), errors.threshold?.message)}
            inputMode="decimal"
            autoComplete="off"
            placeholder={pct ? "3" : "200.00"}
          />
        </Field>
        <Field id={f("cooldown")} label={t("cooldown")} hint={t("cooldownHint")} error={errors.cooldown_minutes?.message}>
          <Input
            {...register("cooldown_minutes")}
            {...describedBy(f("cooldown"), errors.cooldown_minutes?.message, true)}
            type="number"
            inputMode="numeric"
            min={5}
            max={1440}
            step={1}
          />
        </Field>
      </div>
      {create.isError && <ErrorBox error={create.error} />}
      {create.isSuccess && <Notice kind="success">{t("created")}</Notice>}
      <Button type="submit" loading={create.isPending}>
        {create.isPending ? t("creating") : t("create")}
      </Button>
    </form>
  );
}
