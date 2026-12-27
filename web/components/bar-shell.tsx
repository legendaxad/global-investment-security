"use client";

import type { ReactNode } from "react";

import { useBarState } from "./nav-motion";
import { cx } from "./ui";

/** The frame of both top bars: sticky, and a little shorter with a lit edge once the page moves. */
export function BarShell({ children, below }: { children: ReactNode; below?: ReactNode }) {
  const scrolled = useBarState();
  return (
    <header
      style={{ viewTransitionName: "site-bar" }}
      className={cx(
        "sticky top-0 z-30 border-b bg-(--bar) backdrop-blur-md transition-[border-color,box-shadow] duration-300",
        scrolled ? "border-brand-500/35 shadow-[0_12px_32px_-24px_var(--color-brand-500)]" : "border-(--panel-line)",
      )}
    >
      <div className={cx("mx-auto flex max-w-shell items-center gap-2 px-4 transition-[height] duration-300 sm:px-6", scrolled ? "h-13" : "h-16")}>{children}</div>
      {below}
    </header>
  );
}
