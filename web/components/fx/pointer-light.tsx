"use client";

import { useEffect } from "react";

/**
 * Lights the edge of the `.panel` under the mouse. One listener for the whole page, at most one
 * style write per frame, and none at all on touch screens.
 */
export function PointerLight() {
  useEffect(() => {
    if (!window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
    let frame = 0;
    let lit: HTMLElement | null = null;
    let last: PointerEvent | null = null;

    const paint = () => {
      frame = 0;
      if (!last) return;
      const panel = last.target instanceof Element ? last.target.closest<HTMLElement>(".panel") : null;
      if (lit && lit !== panel) delete lit.dataset.lit;
      lit = panel;
      if (!panel) return;
      const box = panel.getBoundingClientRect();
      panel.style.setProperty("--mx", `${last.clientX - box.left}px`);
      panel.style.setProperty("--my", `${last.clientY - box.top}px`);
      panel.dataset.lit = "";
    };
    const onMove = (e: PointerEvent) => {
      last = e;
      frame ||= requestAnimationFrame(paint);
    };
    document.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      document.removeEventListener("pointermove", onMove);
      cancelAnimationFrame(frame);
    };
  }, []);
  return null;
}
