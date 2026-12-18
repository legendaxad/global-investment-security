"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, FlaskConical, Medal, Trophy } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";

import { PriceChange } from "@/components/market";
import { SimulationBanner } from "@/components/simulation-banner";
import { Button, Card, CardTitle, EmptyState, ErrorBox, LoadingRows, PageTitle, cx } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import { formatDate, formatDateTime } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";
import type { Leaderboard, LeaderboardEntry } from "@/lib/types";

const KEY = ["paper", "leaderboard"];
export const NICKNAME_RE = /^[A-Za-z0-9_-]{3,20}$/;

const MEDAL = ["text-amber-500", "text-slate-400", "text-amber-700"];

export function LeaderboardView() {
  const t = useTranslations("leaderboard");
  const tErr = useTranslations("errors");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const q = useQuery({ queryKey: KEY, queryFn: () => api<Leaderboard>("paper/leaderboard"), refetchInterval: 5 * 60_000 });

  if (q.error instanceof ApiError && q.error.code === "paper_disabled") {
    return <EmptyState icon={<FlaskConical className="size-8" />} title={tErr("paper_disabled")} />;
  }

  return (
    <div className="space-y-5">
      <Link href="/paper" className="inline-flex items-center gap-1 text-sm text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white">
        <ArrowLeft className="size-4" aria-hidden />
        {t("back")}
      </Link>
      <PageTitle>{t("title")}</PageTitle>
      <SimulationBanner />
      <p className="text-sm text-slate-600 dark:text-slate-400">{t("intro")}</p>
      {q.isPending ? (
        <LoadingRows rows={5} />
      ) : q.isError ? (
        <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <div className="grid gap-5 lg:grid-cols-3">
          <Card aria-labelledby="lb-table" className="lg:col-span-2">
            <CardTitle id="lb-table">{t("ranking", { count: q.data.players })}</CardTitle>
            {q.data.entries.length === 0 ? (
              <EmptyState icon={<Trophy className="size-6" />} title={t("empty")} />
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm" data-testid="leaderboard">
                  <caption className="sr-only">{t("title")}</caption>
                  <thead>
                    <tr className="text-left text-xs text-slate-500 dark:text-slate-400">
                      <th scope="col" className="w-12 py-2 font-medium">#</th>
                      <th scope="col" className="py-2 font-medium">{t("nickname")}</th>
                      <th scope="col" className="py-2 text-right font-medium">{t("return")}</th>
                      <th scope="col" className="hidden py-2 text-right font-medium sm:table-cell">{t("positions")}</th>
                      <th scope="col" className="hidden py-2 text-right font-medium sm:table-cell">{t("since")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {q.data.entries.map((e) => (
                      <Row key={e.nickname} e={e} mine={q.data.me?.nickname === e.nickname} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">
              {t("note")} {t("updated", { time: formatDateTime(q.data.as_of, locale, timeZone) })}
            </p>
          </Card>
          <JoinCard data={q.data} />
        </div>
      )}
    </div>
  );
}

function Row({ e, mine }: { e: LeaderboardEntry; mine: boolean }) {
  const t = useTranslations("leaderboard");
  const locale = useLocale();
  return (
    <tr className={cx(mine && "bg-brand-50 dark:bg-brand-700/20")}>
      <td className="py-2.5 font-semibold">
        {e.rank <= 3 ? (
          <span className="inline-flex items-center gap-1">
            <Medal className={cx("size-4", MEDAL[e.rank - 1])} aria-hidden />
            {e.rank}
          </span>
        ) : (
          e.rank
        )}
      </td>
      <td className="py-2.5 font-medium">
        {e.nickname}
        {mine && <span className="ml-2 rounded-full bg-brand-600 px-2 py-0.5 text-[10px] font-semibold text-white">{t("you")}</span>}
      </td>
      <td className="py-2.5 text-right">
        <PriceChange pct={e.return_pct} showAbsolute={false} />
      </td>
      <td className="tabular hidden py-2.5 text-right sm:table-cell">{e.positions}</td>
      <td className="hidden py-2.5 text-right text-slate-500 sm:table-cell dark:text-slate-400">{formatDate(`${e.since}T12:00:00Z`, locale, "UTC")}</td>
    </tr>
  );
}

function JoinCard({ data }: { data: Leaderboard }) {
  const t = useTranslations("leaderboard");
  const queryClient = useQueryClient();
  const [name, setName] = useState(data.nickname ?? "");
  const [invalid, setInvalid] = useState(false);
  const save = useMutation({
    mutationFn: (nickname: string | null) => api<Leaderboard>("paper/leaderboard/profile", { method: "PUT", body: { nickname } }),
    onSuccess: (lb) => {
      queryClient.setQueryData(KEY, lb);
      setName(lb.nickname ?? "");
    },
  });
  const joined = data.nickname !== null;
  return (
    <Card aria-labelledby="lb-join">
      <CardTitle id="lb-join">{joined ? t("yourProfile") : t("join")}</CardTitle>
      {joined && data.me && (
        <p className="mb-3 text-sm" data-testid="my-rank">
          {t("yourRank", { rank: data.me.rank, count: data.players })}
        </p>
      )}
      <p className="mb-3 text-sm text-slate-600 dark:text-slate-400">{t("joinText")}</p>
      <form
        className="space-y-2"
        onSubmit={(e) => {
          e.preventDefault();
          if (!NICKNAME_RE.test(name.trim())) return setInvalid(true);
          setInvalid(false);
          save.mutate(name.trim());
        }}
      >
        <label htmlFor="lb-nickname" className="block text-sm font-medium">
          {t("nickname")}
        </label>
        <input
          id="lb-nickname"
          value={name}
          onChange={(e) => setName(e.target.value)}
          maxLength={20}
          autoComplete="off"
          aria-invalid={invalid ? true : undefined}
          aria-describedby="lb-nickname-hint"
          className="h-10 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm dark:border-slate-700 dark:bg-slate-950"
          data-testid="nickname-input"
        />
        <p id="lb-nickname-hint" className={cx("text-xs", invalid ? "text-red-700 dark:text-red-300" : "text-slate-500 dark:text-slate-400")}>
          {t("nicknameHint")}
        </p>
        {save.isError && <ErrorBox error={save.error} />}
        <div className="flex flex-wrap gap-2 pt-1">
          <Button type="submit" loading={save.isPending && save.variables !== null}>
            {joined ? t("rename") : t("joinButton")}
          </Button>
          {joined && (
            <Button type="button" variant="secondary" loading={save.isPending && save.variables === null} onClick={() => save.mutate(null)}>
              {t("leave")}
            </Button>
          )}
        </div>
      </form>
    </Card>
  );
}
