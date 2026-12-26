"use client";

import { UserRound } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { PostList, Tabs, useMyProfile } from "@/components/community";
import { Card, PageTitle } from "@/components/ui";

export function CommunityView() {
  const t = useTranslations("community");
  const me = useMyProfile();
  const [scope, setScope] = useState<"everyone" | "following">("everyone");
  return (
    <div className="mx-auto max-w-3xl">
      <PageTitle
        action={
          <Link
            href="/community/profile"
            className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 text-sm font-medium hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:hover:bg-slate-800"
          >
            <UserRound className="size-4" aria-hidden />
            {me.data && me.data.nickname === null ? t("setUpProfile") : t("editProfile")}
          </Link>
        }
      >
        {t("title")}
      </PageTitle>
      <p className="mb-4 text-sm text-slate-600 dark:text-slate-400">{t("intro")}</p>
      <div className="mb-3">
        <Tabs
          label={t("show")}
          value={scope}
          onChange={setScope}
          options={[["everyone", t("everyone")], ["following", t("following")]]}
        />
      </div>
      <Card aria-label={t("title")}>
        <PostList
          key={scope}
          id={["feed", scope]}
          path="community/feed"
          query={{ scope }}
          empty={scope === "following" ? t("emptyFollowing") : t("emptyEveryone")}
        />
      </Card>
      <p className="mt-3 text-xs text-slate-500 dark:text-slate-400">{t("disclaimer")}</p>
    </div>
  );
}
