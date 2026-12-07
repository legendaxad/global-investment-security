"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useId, useState } from "react";

import { api, seg } from "@/lib/api";
import type { Watchlist } from "@/lib/types";

import { Button, ErrorBox, Input, Notice, Select } from "./ui";

/** Choose a watchlist and add the symbol; with no list yet, create one and add in one step. */
export function AddToWatchlist({ symbol }: { symbol: string }) {
  const t = useTranslations("stock");
  const id = useId();
  const queryClient = useQueryClient();
  const lists = useQuery({ queryKey: ["watchlists"], queryFn: () => api<{ items: Watchlist[] }>("watchlists") });
  const [selected, setSelected] = useState("");
  const [newName, setNewName] = useState("");
  const [done, setDone] = useState<string | null>(null);

  const items = lists.data?.items ?? [];
  useEffect(() => {
    if (!selected && items[0]) setSelected(items[0].id);
  }, [items, selected]);
  useEffect(() => setNewName(t("defaultListName")), [t]);

  const add = useMutation({
    mutationFn: async () => {
      let list = items.find((l) => l.id === selected);
      if (!list) list = await api<Watchlist>("watchlists", { method: "POST", body: { name: newName.trim() || t("defaultListName") } });
      await api(`watchlists/${seg(list.id)}/items`, { method: "POST", body: { symbol } });
      return list;
    },
    onSuccess: (list) => {
      setDone(list.name);
      void queryClient.invalidateQueries({ queryKey: ["watchlists"] });
      void queryClient.invalidateQueries({ queryKey: ["watchlist", list.id] });
    },
  });

  return (
    <div className="space-y-3">
      {lists.isPending ? null : items.length > 0 ? (
        <div className="flex gap-2">
          <label htmlFor={id} className="sr-only">
            {t("chooseList")}
          </label>
          <Select id={id} value={selected} onChange={(e) => { setSelected(e.target.value); setDone(null); add.reset(); }}>
            {items.map((l) => (
              <option key={l.id} value={l.id}>
                {l.name}
              </option>
            ))}
          </Select>
          <Button onClick={() => add.mutate()} loading={add.isPending} className="shrink-0">
            <Plus className="size-4" aria-hidden />
            {add.isPending ? t("adding") : t("add")}
          </Button>
        </div>
      ) : (
        <div className="space-y-2">
          <p className="text-sm text-slate-600 dark:text-slate-400">{t("createListFirst")}</p>
          <div className="flex gap-2">
            <label htmlFor={id} className="sr-only">
              {t("newListName")}
            </label>
            <Input id={id} value={newName} onChange={(e) => setNewName(e.target.value)} maxLength={50} />
            <Button onClick={() => add.mutate()} loading={add.isPending} className="shrink-0">
              <Plus className="size-4" aria-hidden />
              {t("createAndAdd")}
            </Button>
          </div>
        </div>
      )}
      {add.isError && <ErrorBox error={add.error} />}
      {done && add.isSuccess && <Notice kind="success">{t("added", { name: done })}</Notice>}
    </div>
  );
}
