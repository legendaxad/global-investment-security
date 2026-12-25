"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";

import { myProfileKey, useMyProfile } from "@/components/community";
import { Button, Card, ErrorBox, Field, Input, LoadingRows, Notice, PageTitle, describedBy } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { useMe } from "@/lib/hooks";
import type { MyCommunityProfile } from "@/lib/types";

const NICKNAME_RE = /^[A-Za-z0-9_-]{3,20}$/;

export function CommunityProfileView() {
  const t = useTranslations("community");
  const me = useMyProfile();
  return (
    <div className="mx-auto max-w-2xl">
      <Link href="/community" className="mb-3 inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white">
        <ArrowLeft className="size-4" aria-hidden />
        {t("title")}
      </Link>
      <PageTitle>{t("profileTitle")}</PageTitle>
      <Card>
        {me.isPending ? <LoadingRows rows={4} /> : me.isError ? <ErrorBox error={me.error} onRetry={() => void me.refetch()} /> : <ProfileForm initial={me.data} />}
      </Card>
    </div>
  );
}

function Check({ checked, onChange, label, hint, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: ReactNode; hint?: string; disabled?: boolean }) {
  return (
    <label className="flex items-start gap-3 text-sm has-[:disabled]:opacity-60">
      <input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} className="mt-0.5 size-4 accent-brand-600" />
      <span>
        <span className="font-medium">{label}</span>
        {hint && <span className="block text-xs text-slate-500 dark:text-slate-400">{hint}</span>}
      </span>
    </label>
  );
}

function ProfileForm({ initial }: { initial: MyCommunityProfile }) {
  const t = useTranslations("community");
  const tl = useTranslations("leaderboard");
  const tc = useTranslations("common");
  const queryClient = useQueryClient();
  const paper = useMe().data?.paper_trading === true;
  const [nickname, setNickname] = useState(initial.nickname ?? initial.suggested_nickname ?? "");
  const [bio, setBio] = useState(initial.bio ?? "");
  const [isPublic, setPublic] = useState(initial.is_public);
  const [performance, setPerformance] = useState(initial.show_performance);
  const [rank, setRank] = useState(initial.show_rank);
  const [lists, setLists] = useState<ReadonlySet<string>>(new Set(initial.watchlists.filter((w) => w.is_public).map((w) => w.id)));
  const [invalid, setInvalid] = useState(false);
  const save = useMutation({
    mutationFn: () =>
      api<MyCommunityProfile>("community/me", {
        method: "PUT",
        body: {
          nickname: nickname.trim(), bio: bio.trim() || null, is_public: isPublic, show_performance: performance,
          show_rank: rank, public_watchlist_ids: [...lists],
        },
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(myProfileKey, data);
      void queryClient.invalidateQueries({ queryKey: ["community", "profile"] });
      void queryClient.invalidateQueries({ queryKey: ["community", "posts"] });
    },
  });
  const edit = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    save.reset(); // "Saved" no longer matches the form
  };
  const nickError = invalid ? "errors.nickname_invalid" : undefined;
  return (
    <form
      noValidate
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault();
        const ok = NICKNAME_RE.test(nickname.trim());
        setInvalid(!ok);
        if (ok) save.mutate();
      }}
    >
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("profileIntro")}</p>
      <Field id="cm-nickname" label={tl("nickname")} hint={tl("nicknameHint")} error={nickError}>
        <Input {...describedBy("cm-nickname", nickError, true)} value={nickname} maxLength={20} autoComplete="off" onChange={(e) => edit(setNickname)(e.target.value)} />
      </Field>
      <Field id="cm-bio" label={t("bio")} hint={t("bioHint")}>
        <Input {...describedBy("cm-bio", undefined, true)} value={bio} maxLength={200} autoComplete="off" onChange={(e) => edit(setBio)(e.target.value)} />
      </Field>
      <Check checked={isPublic} onChange={edit(setPublic)} label={t("makePublic")} hint={t("makePublicHint")} />
      <fieldset disabled={!isPublic} className="space-y-3 border-l-2 border-slate-200 pl-4 disabled:opacity-60 dark:border-slate-700">
        <legend className="sr-only">{t("whatToShow")}</legend>
        {paper && (
          <>
            <Check checked={performance} onChange={edit(setPerformance)} label={t("showPerformance")} hint={t("showPerformanceHint")} />
            <Check checked={rank} onChange={edit(setRank)} label={t("showRank")} hint={t("showRankHint")} />
          </>
        )}
        {initial.watchlists.length > 0 && <p className="pt-1 text-sm font-medium">{t("publicWatchlists")}</p>}
        {initial.watchlists.map((w) => (
          <Check
            key={w.id}
            checked={lists.has(w.id)}
            label={w.name}
            onChange={edit((on: boolean) => {
              const next = new Set(lists);
              if (on) next.add(w.id);
              else next.delete(w.id);
              setLists(next);
            })}
          />
        ))}
      </fieldset>
      {save.isError && <ErrorBox error={save.error} />}
      {save.isSuccess && (
        <Notice kind="success">
          {tc("saved")}{" "}
          {save.data.nickname && (
            <Link href={`/u/${seg(save.data.nickname)}`} className="font-medium underline">
              {t("viewProfile")}
            </Link>
          )}
        </Notice>
      )}
      <Button type="submit" loading={save.isPending}>
        {tc("save")}
      </Button>
    </form>
  );
}
