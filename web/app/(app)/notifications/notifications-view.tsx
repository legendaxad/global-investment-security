"use client";

import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Bell, Check } from "lucide-react";
import { useTranslations } from "next-intl";

import { unreadKey } from "@/components/app-nav";
import { NotificationItem } from "@/components/notification-item";
import { Button, Card, EmptyState, ErrorBox, LoadingRows, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { useTimeZone } from "@/lib/hooks";
import type { Notification, NotificationsPage } from "@/lib/types";

const PAGE_SIZE = 20;

export function NotificationsView() {
  const t = useTranslations("notifications");
  const timeZone = useTimeZone();
  const queryClient = useQueryClient();
  const q = useInfiniteQuery({
    queryKey: ["notifications", "list"],
    queryFn: ({ pageParam }) => api<NotificationsPage>("notifications", { query: { limit: PAGE_SIZE, before: pageParam } }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });

  const markRead = useMutation({
    mutationFn: (id: number) => api<Notification>(`notifications/${id}/read`, { method: "POST" }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications"] });
      void queryClient.invalidateQueries({ queryKey: unreadKey });
    },
  });

  const items = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <>
      <PageTitle>{t("title")}</PageTitle>
      <Card>
        {q.isPending ? (
          <LoadingRows rows={5} />
        ) : q.isError ? (
          <ErrorBox error={q.error} onRetry={() => void q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState icon={<Bell className="size-6" />} title={t("empty")} />
        ) : (
          <>
            {markRead.isError && <ErrorBox error={markRead.error} />}
            <ul className="divide-y divide-slate-200 dark:divide-slate-800" aria-live="polite" data-testid="notifications">
              {items.map((n) => (
                <NotificationItem
                  key={n.id}
                  n={n}
                  timeZone={timeZone}
                  action={
                    !n.read_at && n.status !== "expired" ? (
                      <Button size="sm" variant="ghost" loading={markRead.isPending && markRead.variables === n.id} onClick={() => markRead.mutate(n.id)}>
                        <Check className="size-4" aria-hidden />
                        <span className="hidden sm:inline">{t("markRead")}</span>
                        <span className="sr-only sm:hidden">{t("markRead")}</span>
                      </Button>
                    ) : null
                  }
                />
              ))}
            </ul>
            {q.hasNextPage && (
              <div className="mt-4 flex justify-center">
                <Button variant="secondary" loading={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>
                  {q.isFetchingNextPage ? t("loadingMore") : t("loadMore")}
                </Button>
              </div>
            )}
          </>
        )}
      </Card>
    </>
  );
}
