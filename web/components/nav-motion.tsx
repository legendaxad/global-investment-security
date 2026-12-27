"use client";

import { useLinkStatus } from "next/link";
import { useCallback, useEffect, useRef, useSyncExternalStore } from "react";

const THRESHOLD = 12;

function onScroll(changed: () => void): () => void {
  window.addEventListener("scroll", changed, { passive: true });
  return () => window.removeEventListener("scroll", changed);
}

/** True once the page has moved: the bar gets shorter and its edge lights up. */
export function useBarState(): boolean {
  return useSyncExternalStore(
    onScroll,
    () => window.scrollY > THRESHOLD,
    () => false,
  );
}

/** Inside a <Link>: a beam along its bottom edge while the next page is loading. */
export function NavPending() {
  const { pending } = useLinkStatus();
  if (!pending) return null;
  return (
    <span aria-hidden className="absolute inset-x-1 bottom-0 h-0.5 overflow-hidden rounded-full">
      <span className="block h-full w-1/3 bg-ion" style={{ animation: "beam 0.9s linear infinite" }} />
    </span>
  );
}

/**
 * One marker behind the menu items. It rests on the current page ([data-active]) and slides to the
 * item under the pointer.
 */
export function useSlider(pathname: string) {
  const trackRef = useRef<HTMLUListElement>(null);
  const markerRef = useRef<HTMLLIElement>(null);

  const place = useCallback((target: Element | null | undefined) => {
    const marker = markerRef.current;
    const track = trackRef.current;
    if (!marker || !track) return;
    if (!target) {
      marker.style.opacity = "0";
      return;
    }
    const from = track.getBoundingClientRect();
    const to = target.getBoundingClientRect();
    // The first time it appears in place; after that it travels.
    marker.style.transition = marker.style.opacity === "1" ? "transform 420ms var(--ease-mech), width 420ms var(--ease-mech), opacity 200ms" : "opacity 200ms";
    marker.style.width = `${to.width}px`;
    marker.style.transform = `translateX(${to.left - from.left}px)`;
    marker.style.opacity = "1";
  }, []);

  const rest = useCallback(() => place(trackRef.current?.querySelector(":scope > li > [data-active]")), [place]);

  useEffect(() => {
    rest();
    const track = trackRef.current;
    if (!track || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(rest); // another language or a loaded font changes the widths
    watch.observe(track);
    return () => watch.disconnect();
  }, [rest, pathname]);

  return {
    trackRef,
    markerRef,
    handlers: {
      onPointerOver: (e: React.PointerEvent) => {
        const item = e.target instanceof Element ? e.target.closest("ul > li") : null;
        if (item?.parentElement === trackRef.current) place(item.querySelector(":scope > a, :scope > button"));
      },
      onPointerLeave: rest,
    },
  };
}
