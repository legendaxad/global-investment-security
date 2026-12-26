"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserPlus, UserRoundX } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";

import { PostList } from "@/components/community";
import { PriceChange } from "@/components/market";
import { Button, Card, CardTitle, EmptyState, ErrorBox, LoadingRows, Notice } from "@/components/ui";
import { ApiError, api, seg } from "@/lib/api";
import { formatDate } from "@/lib/format";
import type { CommunityProfile } from "@/lib/types";

export function UserView({ nickname }: { nickname: string }) {
  const t = useTranslations("community");
  const locale = useLocale();
  const queryClient = useQueryClient();
  const path = `community/users/${seg(nickname)}`;
  const key = ["community", "profile", nickname.toLowerCase()];
  const q = useQuery({ queryKey: key, queryFn: () => api<CommunityProfile>(path) });
  const follow = useMutation({
    mutationFn: (on: boolean) => api<Pick<CommunityProfile, "followed_by_me" | "followers">>(`${path}/follow`, { method: on ? "PUT" : "DELETE" }),
    onSuccess: (state) => {
      queryClient.setQueryData<CommunityProfile>(key, (old) => old && { ...old, ...state });
      void queryClient.invalidateQueries({ queryKey: ["community", "posts", "feed"] });
    },
  });
  if (q.isPending) return <LoadingRows rows={5} />;
  if (q.error instanceof ApiError && q.error.code === "profile_not_found") {
    return (
      <EmptyState icon={<UserRoundX className="size-8" />} title={t("profileNotFound")}>
        {t("profileNotFoundText")}
      </EmptyState>
    );
  }
  if (q.isError) return <ErrorBox error={q.error} onRetry={() => void q.refetch()} />;
  const p = q.data;
  const day = (d: string) => formatDate(`${d}T12:00:00Z`, locale, "UTC");
  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <Card aria-labelledby="user-name">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h1 id="user-name" className="text-2xl font-semibold tracking-tight [overflow-wrap:anywhere]">{p.nickname}</h1>
            {p.bio && <p className="mt-1 text-sm [overflow-wrap:anywhere]">{p.bio}</p>}
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
              {t("followers", { count: p.followers })} · {t("followingCount", { count: p.following })} · {t("joined", { date: day(p.joined) })}
            </p>
          </div>
          {p.is_me ? (
            <Link href="/community/profile" className="text-sm font-medium text-brand-700 hover:underline dark:text-brand-100">
              {t("editProfile")}
            </Link>
          ) : (
            <Button size="sm" variant={p.followed_by_me ? "secondary" : "primary"} loading={follow.isPending} onClick={() => follow.mutate(!p.followed_by_me)}>
              {!p.followed_by_me && <UserPlus className="size-4" aria-hidden />}
              {p.followed_by_me ? t("unfollow") : t("follow")}
            </Button>
          )}
        </div>
        {follow.isError && <div className="mt-3"><ErrorBox error={follow.error} /></div>}
        {p.is_me && !p.is_public && <div className="mt-3"><Notice>{t("onlyYou")}</Notice></div>}
        {(p.performance || p.rank !== null) && (
          <dl className="mt-4 flex flex-wrap gap-x-8 gap-y-3 border-t border-slate-100 pt-4 text-sm dark:border-slate-800">
            {p.performance && (
              <div>
                <dt className="text-xs text-slate-500 dark:text-slate-400">{t("performance")}</dt>
                <dd className="mt-0.5">
                  <PriceChange pct={p.performance.return_pct} showAbsolute={false} />
                  <span className="ml-2 text-xs text-slate-500 dark:text-slate-400">
                    {t("performanceSince", { date: day(p.performance.since), count: p.performance.positions })}
                  </span>
                </dd>
              </div>
            )}
            {p.rank !== null && (
              <div>
                <dt className="text-xs text-slate-500 dark:text-slate-400">{t("rank")}</dt>
                <dd className="mt-0.5 font-medium">
                  <Link href="/paper/leaderboard" className="hover:underline">#{p.rank}</Link>
                </dd>
              </div>
            )}
          </dl>
        )}
      </Card>
      {p.watchlists.length > 0 && (
        <Card aria-labelledby="user-lists">
          <CardTitle id="user-lists">{t("publicWatchlists")}</CardTitle>
          <ul className="space-y-3">
            {p.watchlists.map((w, i) => (
              <li key={i}>
                <p className="mb-1.5 text-sm font-medium">{w.name}</p>
                <div className="flex flex-wrap gap-1.5">
                  {w.symbols.length === 0 && <span className="text-sm text-slate-500 dark:text-slate-400">{t("emptyList")}</span>}
                  {w.symbols.map((s) => (
                    <Link key={s} href={`/stocks/${seg(s)}`} className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700">
                      {s}
                    </Link>
                  ))}
                </div>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card aria-labelledby="user-posts">
        <CardTitle id="user-posts">{t("posts")}</CardTitle>
        <PostList id={["user", nickname.toLowerCase()]} path={`${path}/posts`} empty={t("noUserPosts")} />
      </Card>
      <p className="text-xs text-slate-500 dark:text-slate-400">{t("disclaimer")}</p>
    </div>
  );
}
