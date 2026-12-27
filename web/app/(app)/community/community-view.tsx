"use client";

import { UserRound } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { PostList, useMyProfile } from "@/components/community";
import { buttonClass, Card, PageTitle, Tabs } from "@/components/ui";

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
            className={buttonClass("secondary", "sm")}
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
      <p className="mt-3 text-xs text-slate-600 dark:text-slate-400">{t("disclaimer")}</p>
    </div>
  );
}
