/**
 * Squarified treemap layout (Bruls, Huizing & van Wijk): rectangles whose areas are
 * proportional to their values, kept as close to square as possible.
 */

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export type Placed<T> = Rect & { item: T };

/** Worst (largest) aspect ratio in a row of areas laid along a side of length `side`. */
function worst(row: number[], side: number): number {
  const sum = row.reduce((a, b) => a + b, 0);
  if (sum <= 0 || side <= 0) return Infinity;
  const max = Math.max(...row);
  const min = Math.min(...row);
  const s2 = side * side;
  return Math.max((s2 * max) / (sum * sum), (sum * sum) / (s2 * min));
}

/**
 * Lay out `items` in `bounds`. Items with a value <= 0 are skipped. The output keeps the
 * biggest items first (sorted by value, largest first).
 */
export function squarify<T>(items: readonly T[], value: (item: T) => number, bounds: Rect): Placed<T>[] {
  const nodes = items
    .map((item) => ({ item, v: value(item) }))
    .filter((n) => Number.isFinite(n.v) && n.v > 0)
    .sort((a, b) => b.v - a.v);
  const total = nodes.reduce((a, n) => a + n.v, 0);
  if (total <= 0 || bounds.w <= 0 || bounds.h <= 0) return [];

  const scale = (bounds.w * bounds.h) / total;
  const queue = nodes.map((n) => ({ item: n.item, area: n.v * scale }));
  const out: Placed<T>[] = [];
  let { x, y, w, h } = bounds;

  while (queue.length > 0) {
    const side = Math.min(w, h);
    const row = [queue.shift() as (typeof queue)[number]];
    const areas = () => row.map((r) => r.area);
    for (let next = queue[0]; next !== undefined; next = queue[0]) {
      if (worst([...areas(), next.area], side) > worst(areas(), side)) break;
      row.push(next);
      queue.shift();
    }
    const rowSum = areas().reduce((a, b) => a + b, 0);
    const last = queue.length === 0;
    if (w >= h) {
      // A column on the left; the final row takes the rest exactly (no rounding gaps).
      const colW = last ? w : rowSum / h;
      let cy = y;
      row.forEach((r, k) => {
        const ch = k === row.length - 1 ? y + h - cy : r.area / colW;
        out.push({ item: r.item, x, y: cy, w: colW, h: ch });
        cy += ch;
      });
      x += colW;
      w -= colW;
    } else {
      const rowH = last ? h : rowSum / w;
      let cx = x;
      row.forEach((r, k) => {
        const cw = k === row.length - 1 ? x + w - cx : r.area / rowH;
        out.push({ item: r.item, x: cx, y, w: cw, h: rowH });
        cx += cw;
      });
      y += rowH;
      h -= rowH;
    }
  }
  return out;
}
