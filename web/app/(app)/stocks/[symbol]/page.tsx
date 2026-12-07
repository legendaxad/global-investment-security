import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { SYMBOL_RE } from "@/lib/schemas";

import { StockView } from "./stock-view";

type Params = Promise<{ symbol: string }>;

export async function generateMetadata({ params }: { params: Params }): Promise<Metadata> {
  const { symbol } = await params;
  return { title: decodeURIComponent(symbol).toUpperCase().slice(0, 16) };
}

export default async function StockPage({ params }: { params: Params }) {
  const symbol = decodeURIComponent((await params).symbol).toUpperCase();
  if (!SYMBOL_RE.test(symbol)) notFound();
  return <StockView symbol={symbol} />;
}
