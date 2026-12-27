"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, List, Pencil, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import { useForm } from "react-hook-form";

import { Button, Card, EmptyState, ErrorBox, Field, Input, LoadingRows, PageTitle, describedBy } from "@/components/ui";
import { api, seg } from "@/lib/api";
import { watchlistNameSchema } from "@/lib/schemas";
import type { Watchlist } from "@/lib/types";
import { zodResolver } from "@/lib/zod-resolver";

export function WatchlistsView() {
  const t = useTranslations("watchlists");
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: () => api<{ items: Watchlist[] }>("watchlists") });
  return (
    <>
      <PageTitle>{t("title")}</PageTitle>
      <div className="grid items-start gap-5 lg:grid-cols-[21rem_minmax(0,1fr)]">
        <Card>
          <CreateWatchlist />
        </Card>
        <Card>
          {lists.isPending ? (
            <LoadingRows rows={3} />
          ) : lists.isError ? (
            <ErrorBox error={lists.error} onRetry={() => void lists.refetch()} />
          ) : lists.data.items.length === 0 ? (
            <EmptyState icon={<List className="size-6" />} title={t("empty")} />
          ) : (
            <ul className="divide-y divide-(--panel-line)" data-testid="watchlists">
              {lists.data.items.map((wl) => (
                <WatchlistRow key={wl.id} wl={wl} />
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}

function CreateWatchlist() {
  const t = useTranslations("watchlists");
  const id = useId();
  const queryClient = useQueryClient();
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm({ resolver: zodResolver(watchlistNameSchema), defaultValues: { name: "" } });
  const create = useMutation({
    mutationFn: (body: { name: string }) => api<Watchlist>("watchlists", { method: "POST", body }),
    onSuccess: () => {
      reset({ name: "" });
      void queryClient.invalidateQueries({ queryKey: ["watchlists"] });
    },
  });
  return (
    <form onSubmit={handleSubmit((v) => create.mutate(v))} noValidate className="space-y-3">
      <div className="flex items-end gap-2">
        <Field id={id} label={t("newName")} error={errors.name?.message} className="flex-1">
          <Input {...register("name")} {...describedBy(id, errors.name?.message)} maxLength={50} autoComplete="off" />
        </Field>
        <Button type="submit" loading={create.isPending} className={errors.name ? "mb-7" : undefined}>
          <Plus className="size-4" aria-hidden />
          {create.isPending ? t("creating") : t("create")}
        </Button>
      </div>
      {create.isError && <ErrorBox error={create.error} />}
    </form>
  );
}

function WatchlistRow({ wl }: { wl: Watchlist }) {
  const t = useTranslations("watchlists");
  const tc = useTranslations("common");
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(wl.name);
  const inputId = useId();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["watchlists"] });

  const rename = useMutation({
    mutationFn: () => api<Watchlist>(`watchlists/${seg(wl.id)}`, { method: "PATCH", body: { name: name.trim() } }),
    onSuccess: () => {
      setEditing(false);
      refresh();
    },
  });
  const remove = useMutation({
    mutationFn: () => api(`watchlists/${seg(wl.id)}`, { method: "DELETE" }),
    onSuccess: refresh,
  });

  return (
    <li className="row-link px-2 py-3">
      {editing ? (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (name.trim()) rename.mutate();
          }}
        >
          <label htmlFor={inputId} className="sr-only">
            {t("renameLabel", { name: wl.name })}
          </label>
          <Input id={inputId} value={name} onChange={(e) => setName(e.target.value)} maxLength={50} className="min-w-0 flex-1" autoFocus />
          <Button type="submit" size="sm" loading={rename.isPending} disabled={!name.trim()}>
            {tc("save")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setName(wl.name); rename.reset(); }}>
            {tc("cancel")}
          </Button>
        </form>
      ) : (
        <div className="flex items-center gap-2">
          <Link href={`/watchlists/${seg(wl.id)}`} className="group flex min-h-11 min-w-0 flex-1 items-center gap-3" aria-label={t("open", { name: wl.name })}>
            <List className="size-5 shrink-0 text-brand-600 dark:text-brand-300" aria-hidden />
            <span className="min-w-0 flex-1">
              <span className="block truncate font-medium text-slate-900 group-hover:text-brand-700 dark:text-white">{wl.name}</span>
              <span className="text-xs text-slate-600 dark:text-slate-400">{t("items", { count: wl.item_count })}</span>
            </span>
            <ChevronRight className="size-4 text-slate-400" aria-hidden />
          </Link>
          <Button size="sm" variant="ghost" onClick={() => setEditing(true)} aria-label={`${tc("rename")}: ${wl.name}`}>
            <Pencil className="size-4" aria-hidden />
          </Button>
          <Button
            size="sm"
            variant="ghost"
            loading={remove.isPending}
            aria-label={`${tc("delete")}: ${wl.name}`}
            onClick={() => {
              if (window.confirm(tc("confirmDelete", { name: wl.name }))) remove.mutate();
            }}
          >
            <Trash2 className="size-4 text-red-600 dark:text-red-400" aria-hidden />
          </Button>
        </div>
      )}
      {(rename.isError || remove.isError) && (
        <div className="mt-2">
          <ErrorBox error={rename.error ?? remove.error} />
        </div>
      )}
    </li>
  );
}
