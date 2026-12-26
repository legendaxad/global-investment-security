"use client";

import { useInfiniteQuery, useMutation, useQuery, useQueryClient, type InfiniteData, type QueryKey } from "@tanstack/react-query";
import { Flag, MessageCircle, MessagesSquare, Trash2 } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState, type ReactNode } from "react";

import { Button, Card, CardTitle, EmptyState, ErrorBox, LoadingRows, Notice, Select, cx } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { formatRelative } from "@/lib/format";
import { useTimeZone } from "@/lib/hooks";
import type { CommunityPost, CommunityPostsPage, MyCommunityProfile } from "@/lib/types";

export const MAX_BODY = 1000;
export const myProfileKey = ["community", "me"] as const;
const REASONS = ["spam", "abuse", "scam", "other"] as const;

export function useMyProfile() {
  return useQuery({ queryKey: myProfileKey, queryFn: () => api<MyCommunityProfile>("community/me"), staleTime: 60_000 });
}

/** After a post, comment or delete: every list and comment count may have changed. */
function useRefreshPosts() {
  const queryClient = useQueryClient();
  return () => void queryClient.invalidateQueries({ queryKey: ["community", "posts"] });
}

/** A text box for a post or a comment, or a link to pick a nickname first. */
export function Composer({ path, label, placeholder, submit }: { path: string; label: string; placeholder: string; submit: string }) {
  const t = useTranslations("community");
  const id = useId();
  const me = useMyProfile();
  const refresh = useRefreshPosts();
  const [text, setText] = useState("");
  const send = useMutation({
    mutationFn: (body: string) => api<CommunityPost>(path, { method: "POST", body: { body } }),
    onSuccess: () => {
      setText("");
      refresh();
    },
  });
  if (me.isPending) return null;
  if (me.isError) return <ErrorBox error={me.error} onRetry={() => void me.refetch()} />;
  if (me.data.nickname === null) {
    return (
      <Notice>
        {t("needNickname")}{" "}
        <Link href="/community/profile" className="font-medium underline">
          {t("setUpProfile")}
        </Link>
      </Notice>
    );
  }
  const body = text.trim();
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (body && !send.isPending) send.mutate(body);
      }}
    >
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <textarea
        id={id}
        value={text}
        onChange={(e) => setText(e.target.value)}
        maxLength={MAX_BODY}
        rows={2}
        placeholder={placeholder}
        className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-base placeholder:text-slate-400 focus:border-brand-500 sm:text-sm dark:border-slate-700 dark:bg-slate-950"
      />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs text-slate-500 dark:text-slate-400">
          {t("postingAs", { name: me.data.nickname })} · <span className="tabular">{text.length}/{MAX_BODY}</span>
        </span>
        <Button type="submit" size="sm" loading={send.isPending} disabled={!body}>
          {submit}
        </Button>
      </div>
      {send.isError && <ErrorBox error={send.error} />}
    </form>
  );
}

function usePosts(key: QueryKey, path: string, query: Record<string, string | number> = {}) {
  return useInfiniteQuery<CommunityPostsPage, Error, InfiniteData<CommunityPostsPage>, QueryKey, number | null>({
    queryKey: ["community", "posts", ...key],
    queryFn: ({ pageParam }) => api<CommunityPostsPage>(path, { query: { ...query, cursor: pageParam } }),
    initialPageParam: null,
    getNextPageParam: (page) => page.next_cursor,
  });
}

/** Posts with "Show more". `showSymbol`: link each post to its stock (off on the stock's own page). */
export function PostList({
  id,
  path,
  query,
  empty,
  showSymbol = true,
}: {
  id: QueryKey;
  path: string;
  query?: Record<string, string>;
  empty: ReactNode;
  showSymbol?: boolean;
}) {
  const t = useTranslations("community");
  const posts = usePosts(id, path, query);
  if (posts.isPending) return <LoadingRows rows={3} />;
  if (posts.isError) return <ErrorBox error={posts.error} onRetry={() => void posts.refetch()} />;
  const items = posts.data.pages.flatMap((p) => p.items);
  if (items.length === 0) return <EmptyState icon={<MessagesSquare className="size-6" />} title={empty} />;
  return (
    <>
      <ul className="divide-y divide-slate-100 dark:divide-slate-800" data-testid="posts">
        {items.map((p) => (
          <li key={p.id} className="py-4 first:pt-0 last:pb-0">
            <PostBody post={p} showSymbol={showSymbol} />
            <Comments post={p} />
          </li>
        ))}
      </ul>
      {posts.hasNextPage && (
        <Button variant="secondary" size="sm" className="mt-3" loading={posts.isFetchingNextPage} onClick={() => void posts.fetchNextPage()}>
          {t("showMore")}
        </Button>
      )}
    </>
  );
}

function PostBody({ post, showSymbol = false }: { post: CommunityPost; showSymbol?: boolean }) {
  const t = useTranslations("community");
  const tc = useTranslations("common");
  const locale = useLocale();
  const timeZone = useTimeZone();
  const refresh = useRefreshPosts();
  const [panel, setPanel] = useState<"delete" | "report" | null>(null);
  const [reported, setReported] = useState(false);
  const [reason, setReason] = useState<string>(REASONS[0]);
  const reasonId = useId();
  const remove = useMutation({
    mutationFn: () => api<void>(`community/posts/${post.id}`, { method: "DELETE" }),
    onSuccess: refresh,
  });
  const report = useMutation({
    mutationFn: () => api<void>(`community/posts/${post.id}/report`, { method: "POST", body: { reason } }),
    onSuccess: () => {
      setReported(true);
      setPanel(null);
    },
  });
  const { nickname, is_public } = post.author;
  const iconBtn = "inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-white";
  return (
    <article>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
        {is_public || post.mine ? (
          <Link href={`/u/${seg(nickname)}`} className="font-semibold hover:underline">
            {nickname}
          </Link>
        ) : (
          <span className="font-semibold">{nickname}</span>
        )}
        {showSymbol && (
          <Link
            href={`/stocks/${seg(post.symbol)}`}
            className="rounded-full bg-brand-50 px-2 py-0.5 text-xs font-semibold text-brand-700 hover:underline dark:bg-slate-800 dark:text-brand-100"
          >
            {post.symbol}
          </Link>
        )}
        <time dateTime={post.created_at} className="text-xs text-slate-500 dark:text-slate-400">
          {formatRelative(post.created_at, locale, undefined, timeZone)}
        </time>
        <span className="ml-auto">
          {post.mine ? (
            <button type="button" className={iconBtn} aria-expanded={panel === "delete"} onClick={() => setPanel(panel === "delete" ? null : "delete")}>
              <Trash2 className="size-3.5" aria-hidden />
              {tc("delete")}
            </button>
          ) : reported ? (
            <span role="status" className="px-2 text-xs text-slate-500 dark:text-slate-400">
              {t("reported")}
            </span>
          ) : (
            <button type="button" className={iconBtn} aria-expanded={panel === "report"} onClick={() => setPanel(panel === "report" ? null : "report")}>
              <Flag className="size-3.5" aria-hidden />
              {t("report")}
            </button>
          )}
        </span>
      </div>
      {/* Plain text only: links and markup in a post are never made clickable. */}
      <p className="mt-1 whitespace-pre-wrap text-sm [overflow-wrap:anywhere]">{post.body}</p>
      {panel === "delete" && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
          <span>{t("deleteConfirm")}</span>
          <Button size="sm" variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>
            {tc("delete")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setPanel(null)}>
            {tc("cancel")}
          </Button>
        </div>
      )}
      {panel === "report" && (
        <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
          <label htmlFor={reasonId}>{t("reportWhy")}</label>
          <Select id={reasonId} value={reason} onChange={(e) => setReason(e.target.value)} className="max-w-64">
            {REASONS.map((r) => (
              <option key={r} value={r}>
                {t(`reason_${r}`)}
              </option>
            ))}
          </Select>
          <Button size="sm" loading={report.isPending} onClick={() => report.mutate()}>
            {t("sendReport")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setPanel(null)}>
            {tc("cancel")}
          </Button>
        </div>
      )}
      {(remove.isError || report.isError) && (
        <div className="mt-2">
          <ErrorBox error={remove.error ?? report.error} />
        </div>
      )}
    </article>
  );
}

function Comments({ post }: { post: CommunityPost }) {
  const t = useTranslations("community");
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <div className="mt-1">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        className="inline-flex min-h-8 items-center gap-1.5 rounded-md text-xs font-medium text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
      >
        <MessageCircle className="size-4" aria-hidden />
        {t("comments", { count: post.comments })}
      </button>
      {open && (
        <div id={id} className="mt-2 space-y-3 border-l-2 border-slate-200 pl-3 dark:border-slate-700">
          <CommentList post={post} />
          <Composer path={`community/posts/${post.id}/comments`} label={t("commentLabel")} placeholder={t("commentPlaceholder")} submit={t("comment")} />
        </div>
      )}
    </div>
  );
}

function CommentList({ post }: { post: CommunityPost }) {
  const t = useTranslations("community");
  const comments = usePosts(["comments", post.id], `community/posts/${post.id}/comments`);
  if (comments.isPending) return <LoadingRows rows={1} />;
  if (comments.isError) return <ErrorBox error={comments.error} onRetry={() => void comments.refetch()} />;
  const items = comments.data.pages.flatMap((p) => p.items);
  if (items.length === 0) return null;
  return (
    <>
      <ul className="space-y-3">
        {items.map((c) => (
          <li key={c.id}>
            <PostBody post={c} />
          </li>
        ))}
      </ul>
      {comments.hasNextPage && (
        <Button variant="ghost" size="sm" loading={comments.isFetchingNextPage} onClick={() => void comments.fetchNextPage()}>
          {t("showMore")}
        </Button>
      )}
    </>
  );
}

/** The discussion card on a stock page. */
export function StockDiscussion({ symbol }: { symbol: string }) {
  const t = useTranslations("community");
  const path = `community/stocks/${seg(symbol)}/posts`;
  return (
    <Card aria-labelledby="discussion" id="discussion-card">
      <CardTitle id="discussion">{t("discussion", { symbol })}</CardTitle>
      <div className="space-y-4">
        <Composer path={path} label={t("postLabel", { symbol })} placeholder={t("postPlaceholder", { symbol })} submit={t("post")} />
        <PostList id={["stock", symbol]} path={path} empty={t("noPosts", { symbol })} showSymbol={false} />
      </div>
      <p className="mt-4 text-xs text-slate-500 dark:text-slate-400">{t("disclaimer")}</p>
    </Card>
  );
}

export function Tabs<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: ReadonlyArray<readonly [T, string]>; onChange: (v: T) => void }) {
  return (
    <div role="group" aria-label={label} className="flex gap-1.5">
      {options.map(([key, text]) => (
        <button
          key={key}
          type="button"
          aria-pressed={value === key}
          onClick={() => onChange(key)}
          className={cx(
            "min-h-9 rounded-full px-3 text-sm font-medium",
            value === key ? "bg-brand-600 text-white" : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200",
          )}
        >
          {text}
        </button>
      ))}
    </div>
  );
}
