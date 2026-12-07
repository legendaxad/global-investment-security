"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, KeyRound, ShieldCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";

import { PasswordInput } from "@/components/password-input";
import { QrImage } from "@/components/qr";
import { Button, ErrorBox, Field, Input, Notice, describedBy } from "@/components/ui";
import { api } from "@/lib/api";
import { meKey } from "@/lib/hooks";
import { confirmSchema, totpSchema } from "@/lib/schemas";
import type { User } from "@/lib/types";
import { zodResolver } from "@/lib/zod-resolver";

type Mode = { kind: "idle" } | { kind: "setup"; uri: string; secret: string } | { kind: "codes"; codes: string[] } | { kind: "disable" } | { kind: "regenerate" };

export function TwoFactorSection({ user }: { user: User }) {
  const t = useTranslations("settings");
  const queryClient = useQueryClient();
  const [mode, setMode] = useState<Mode>({ kind: "idle" });
  const [message, setMessage] = useState<string | null>(null);

  const start = useMutation({
    mutationFn: () => api<{ otpauth_uri: string; secret: string }>("auth/2fa/setup", { method: "POST" }),
    onSuccess: (d) => {
      setMessage(null);
      setMode({ kind: "setup", uri: d.otpauth_uri, secret: d.secret });
    },
  });

  const finish = (text: string) => {
    setMode({ kind: "idle" });
    setMessage(text);
    void queryClient.invalidateQueries({ queryKey: meKey });
  };

  return (
    <div className="space-y-4">
      <p className="flex items-center gap-2 text-sm">
        <ShieldCheck className={user.is_2fa_enabled ? "size-5 text-emerald-600" : "size-5 text-slate-400"} aria-hidden />
        <span className="font-medium">{t("twofa")}:</span>
        <span data-testid="twofa-status" className={user.is_2fa_enabled ? "text-emerald-700 dark:text-emerald-300" : "text-slate-600 dark:text-slate-400"}>
          {user.is_2fa_enabled ? t("twofaOn") : t("twofaOff")}
        </span>
      </p>
      {message && <Notice kind="success">{message}</Notice>}

      {mode.kind === "codes" ? (
        <RecoveryCodes codes={mode.codes} onDone={() => finish(t("enabled"))} />
      ) : mode.kind === "setup" ? (
        <SetupStep uri={mode.uri} secret={mode.secret} onVerified={(codes) => setMode({ kind: "codes", codes })} onCancel={() => setMode({ kind: "idle" })} />
      ) : mode.kind === "disable" || mode.kind === "regenerate" ? (
        <ConfirmStep
          kind={mode.kind}
          onCancel={() => setMode({ kind: "idle" })}
          onDone={(codes) => (codes ? setMode({ kind: "codes", codes }) : finish(t("disabled")))}
        />
      ) : user.is_2fa_enabled ? (
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => { setMessage(null); setMode({ kind: "regenerate" }); }}>
            <KeyRound className="size-4" aria-hidden />
            {t("regenerate")}
          </Button>
          <Button variant="danger" onClick={() => { setMessage(null); setMode({ kind: "disable" }); }}>
            {t("disable")}
          </Button>
        </div>
      ) : (
        <>
          <p className="text-sm text-slate-600 dark:text-slate-400">{t("twofaIntro")}</p>
          {start.isError && <ErrorBox error={start.error} />}
          <Button onClick={() => start.mutate()} loading={start.isPending}>
            {start.isPending ? t("starting") : t("enable")}
          </Button>
        </>
      )}
    </div>
  );
}

function SetupStep({ uri, secret, onVerified, onCancel }: { uri: string; secret: string; onVerified: (codes: string[]) => void; onCancel: () => void }) {
  const t = useTranslations("settings");
  const tc = useTranslations("common");
  const ta = useTranslations("auth");
  const id = useId();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm({ resolver: zodResolver(totpSchema), defaultValues: { code: "" } });
  const verify = useMutation({
    mutationFn: (code: string) => api<{ recovery_codes: string[] }>("auth/2fa/verify", { method: "POST", body: { code } }),
    onSuccess: (d) => onVerified(d.recovery_codes),
  });
  return (
    <div className="space-y-4">
      <p className="text-sm font-medium">{t("scan")}</p>
      <QrImage text={uri} alt={t("qrAlt")} />
      <div>
        <p className="text-sm text-slate-600 dark:text-slate-400">{t("manual")}</p>
        <code data-testid="totp-secret" className="mt-1 block break-all rounded-md bg-slate-100 px-2 py-1.5 font-mono text-sm tracking-wider select-all dark:bg-slate-800">
          {secret}
        </code>
      </div>
      <form onSubmit={handleSubmit((v) => verify.mutate(v.code))} noValidate className="space-y-3">
        <Field id={id} label={t("enterCode")} error={errors.code?.message}>
          <Input {...register("code")} {...describedBy(id, errors.code?.message)} inputMode="numeric" autoComplete="one-time-code" maxLength={6} placeholder="123456" className="tabular max-w-40 tracking-widest" />
        </Field>
        {verify.isError && <ErrorBox error={verify.error} />}
        <div className="flex gap-2">
          <Button type="submit" loading={verify.isPending}>
            {verify.isPending ? ta("verifying") : t("confirmEnable")}
          </Button>
          <Button variant="ghost" onClick={onCancel}>
            {tc("cancel")}
          </Button>
        </div>
      </form>
    </div>
  );
}

function ConfirmStep({ kind, onCancel, onDone }: { kind: "disable" | "regenerate"; onCancel: () => void; onDone: (codes?: string[]) => void }) {
  const t = useTranslations("settings");
  const tc = useTranslations("common");
  const ta = useTranslations("auth");
  const uid = useId();
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm({ resolver: zodResolver(confirmSchema), defaultValues: { password: "", code: "" } });
  const confirm = useMutation({
    mutationFn: async (body: { password: string; code: string }) => {
      if (kind === "disable") {
        await api("auth/2fa/disable", { method: "POST", body });
        return undefined;
      }
      return (await api<{ recovery_codes: string[] }>("auth/2fa/recovery-codes/regenerate", { method: "POST", body })).recovery_codes;
    },
    onSuccess: (codes) => onDone(codes),
  });
  return (
    <form onSubmit={handleSubmit((v) => confirm.mutate(v))} noValidate className="space-y-3">
      <p className="font-medium">{kind === "disable" ? t("disableTitle") : t("regenerateTitle")}</p>
      <p className="text-sm text-slate-600 dark:text-slate-400">{kind === "disable" ? t("disableText") : t("regenerateText")}</p>
      <Field id={`${uid}-pw`} label={ta("password")} error={errors.password?.message}>
        <PasswordInput {...register("password")} {...describedBy(`${uid}-pw`, errors.password?.message)} autoComplete="current-password" />
      </Field>
      <Field id={`${uid}-code`} label={ta("code")} error={errors.code?.message}>
        <Input {...register("code")} {...describedBy(`${uid}-code`, errors.code?.message)} autoComplete="one-time-code" maxLength={9} className="tabular max-w-40 tracking-widest" />
      </Field>
      {confirm.isError && <ErrorBox error={confirm.error} />}
      <div className="flex gap-2">
        <Button type="submit" variant={kind === "disable" ? "danger" : "primary"} loading={confirm.isPending}>
          {kind === "disable" ? t("confirmDisable") : t("confirmRegenerate")}
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          {tc("cancel")}
        </Button>
      </div>
    </form>
  );
}

/** Shown once: copy, download, and an "I saved them" checkbox before closing. */
function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const t = useTranslations("settings");
  const tc = useTranslations("common");
  const [saved, setSaved] = useState(false);
  const [copied, setCopied] = useState(false);
  const text = codes.join("\n");

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  function download() {
    const url = URL.createObjectURL(new Blob([`${text}\n`], { type: "text/plain" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "recovery-codes.txt";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="space-y-3 rounded-lg border border-amber-300 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-950/30">
      <p className="font-semibold">{t("recoveryTitle")}</p>
      <p className="text-sm">{t("recoveryText")}</p>
      <ol className="grid grid-cols-2 gap-x-4 gap-y-1 font-mono text-sm" data-testid="recovery-codes">
        {codes.map((c) => (
          <li key={c} className="tabular">
            {c}
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" onClick={() => void copy()}>
          <Copy className="size-4" aria-hidden />
          {copied ? tc("copied") : t("copyCodes")}
        </Button>
        <Button size="sm" variant="secondary" onClick={download}>
          <Download className="size-4" aria-hidden />
          {t("downloadCodes")}
        </Button>
      </div>
      <p className="sr-only" aria-live="polite">
        {copied ? tc("copied") : ""}
      </p>
      <label className="flex items-center gap-2 text-sm font-medium">
        <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} className="size-4" />
        {t("savedCheckbox")}
      </label>
      <Button onClick={onDone} disabled={!saved}>
        {t("done")}
      </Button>
    </div>
  );
}
