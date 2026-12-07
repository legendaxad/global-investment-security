"use client";

import { useTranslations } from "next-intl";

import { Card, CardTitle, ErrorBox, LoadingRows, PageTitle } from "@/components/ui";
import { useMe } from "@/lib/hooks";

import { DeleteAccountSection } from "./delete-account-section";
import { ProfileForm } from "./profile-form";
import { TelegramSection } from "./telegram-section";
import { TwoFactorSection } from "./two-factor-section";

export function SettingsView() {
  const t = useTranslations("settings");
  const me = useMe();
  return (
    <>
      <PageTitle>{t("title")}</PageTitle>
      {me.isPending ? (
        <Card>
          <LoadingRows rows={4} />
        </Card>
      ) : me.isError ? (
        <ErrorBox error={me.error} onRetry={() => void me.refetch()} />
      ) : (
        <div className="grid gap-5 lg:grid-cols-2">
          <Card aria-labelledby="profile" className="lg:col-span-2">
            <CardTitle id="profile">{t("profile")}</CardTitle>
            <ProfileForm user={me.data} />
          </Card>
          <Card aria-labelledby="security">
            <CardTitle id="security">{t("security")}</CardTitle>
            <TwoFactorSection user={me.data} />
          </Card>
          <Card aria-labelledby="telegram" id="telegram-card">
            <CardTitle id="telegram">{t("telegram")}</CardTitle>
            <TelegramSection user={me.data} />
          </Card>
          <Card aria-labelledby="danger" className="border-red-200 lg:col-span-2 dark:border-red-900/60">
            <CardTitle id="danger">{t("dangerZone")}</CardTitle>
            <DeleteAccountSection user={me.data} />
          </Card>
        </div>
      )}
    </>
  );
}
