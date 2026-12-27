import type { Candle, ChartRange } from "@/lib/types";

const DAYS: Record<ChartRange, number> = { "1M": 22, "3M": 65, "6M": 130, "1Y": 252, "2Y": 504 };
const DAY_MS = 86_400_000;
/** A fixed last day, so the server, the browser and every visitor get the same picture. */
const LAST_DAY = Date.UTC(2026, 11, 18);

/** Repeatable noise in 0..1 (mulberry32). */
function noise(seed: number): () => number {
  let a = seed;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4_294_967_296;
  };
}

function build(): Candle[] {
  const next = noise(27);
  const days: number[] = [];
  for (let day = LAST_DAY; days.length < DAYS["2Y"]; day -= DAY_MS) {
    const weekday = new Date(day).getUTCDay();
    if (weekday !== 0 && weekday !== 6) days.unshift(day);
  }
  let close = 84;
  return days.map((day, i) => {
    const swing = Math.sin(i / 34) * 0.0028 + Math.sin(i / 11) * 0.0018;
    const open = close * (1 + (next() - 0.5) * 0.008);
    close = open * (1 + swing + 0.0007 + (next() - 0.5) * 0.03);
    const high = Math.max(open, close) * (1 + next() * 0.011);
    const low = Math.min(open, close) * (1 - next() * 0.011);
    return { ts: new Date(day).toISOString(), open, high, low, close, volume: Math.round(2e6 + next() * 4e6 + Math.abs(close - open) * 9e5) };
  });
}

let all: Candle[] | null = null;

/** Invented prices for the chart demo on the home page. Always shown with a note that says so. */
export function sampleCandles(range: ChartRange): Candle[] {
  all ??= build();
  return all.slice(-DAYS[range]);
}
