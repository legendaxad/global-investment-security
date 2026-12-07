import { notFound } from "next/navigation";

import { WatchlistDetailView } from "./watchlist-detail-view";

export default async function WatchlistPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!/^[A-Za-z0-9-]{1,64}$/.test(id)) notFound();
  return <WatchlistDetailView id={id} />;
}
