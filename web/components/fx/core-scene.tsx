"use client";

import { Pause, Play } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { cx } from "@/components/ui";
import { buildPlates, clamp01, drawCore, servo } from "@/lib/fx/core";
import { useReducedMotion } from "@/lib/fx/motion";

const ARRIVAL_MS = 2200;
const FRAME_MS = 1000 / 60;

/**
 * The machine at the centre of the home and sign-in pages. It assembles once, follows the pointer
 * and opens as the page scrolls. It draws only while visible, and holds one still frame when
 * paused or when the visitor prefers less motion.
 */
export function CoreScene({ className, resting = 0 }: { className?: string; /** How far open it sits before any scrolling, 0..1. */ resting?: number }) {
  const t = useTranslations("fx");
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const reduced = useReducedMotion();
  const [paused, setPaused] = useState(false);
  const still = reduced || paused;
  /** Carries the scene over a pause, so it resumes where it stopped. */
  const clock = useRef(0);

  useEffect(() => {
    const host = box.current;
    const target = canvas.current;
    const ctx = target?.getContext("2d");
    if (!host || !target || !ctx) return;
    const plates = buildPlates();
    let size = 0;
    let frame = 0;
    let visible = false;
    let last = 0;
    const aim = { x: 0, y: 0 };
    const at = { x: 0, y: 0, open: resting };

    const scrolled = () => {
      const { top, height } = host.getBoundingClientRect();
      return height ? clamp01((window.innerHeight * 0.12 - top) / (height * 0.8)) : 0;
    };
    const paint = () => {
      if (!size) return;
      const time = clock.current;
      drawCore(ctx, plates, {
        size,
        yaw: time * 0.00016 + at.x * 0.5,
        pitch: 0.32 + at.y * 0.35,
        open: at.open,
        arrival: reduced ? 1 : clamp01(time / ARRIVAL_MS),
        time,
      });
    };
    const loop = (now: number) => {
      frame = requestAnimationFrame(loop);
      const step = now - last;
      if (step < FRAME_MS - 2) return;
      last = now;
      clock.current += Math.min(step, 50);
      const ease = 1 - Math.exp(-step / 180);
      at.x += (aim.x - at.x) * ease;
      at.y += (aim.y - at.y) * ease;
      // Between scrolls the shell breathes a little, so it never looks frozen.
      const breath = servo(clock.current / ARRIVAL_MS - 1) * 0.1 * (1 + Math.sin(clock.current * 0.0007));
      at.open += (Math.max(resting, scrolled()) + breath - at.open) * ease;
      paint();
    };
    const run = () => {
      cancelAnimationFrame(frame);
      if (still) {
        at.open = Math.max(resting, 0.16);
        paint();
      } else if (visible && !document.hidden) {
        last = performance.now();
        frame = requestAnimationFrame(loop);
      }
    };
    const onMove = (e: PointerEvent) => {
      aim.x = (e.clientX / window.innerWidth) * 2 - 1;
      aim.y = (e.clientY / window.innerHeight) * 2 - 1;
    };
    const resize = new ResizeObserver(() => {
      size = host.clientWidth;
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      target.width = Math.round(size * ratio);
      target.height = Math.round(size * ratio);
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
      paint();
    });
    const seen = new IntersectionObserver(([entry]) => {
      visible = entry?.isIntersecting ?? false;
      run();
    });
    resize.observe(host);
    seen.observe(host);
    document.addEventListener("visibilitychange", run);
    if (!still) window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      seen.disconnect();
      document.removeEventListener("visibilitychange", run);
      window.removeEventListener("pointermove", onMove);
    };
  }, [still, reduced, resting]);

  return (
    <div className={cx("relative", className)}>
      <div ref={box} className="aspect-square w-full" aria-hidden>
        <canvas ref={canvas} className="size-full" />
      </div>
      {!reduced && (
        <button
          type="button"
          onClick={() => setPaused((p) => !p)}
          aria-label={paused ? t("play") : t("pause")}
          title={paused ? t("play") : t("pause")}
          className="absolute bottom-2 right-2 inline-flex size-9 items-center justify-center rounded-md text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
        >
          {paused ? <Play className="size-4" aria-hidden /> : <Pause className="size-4" aria-hidden />}
        </button>
      )}
    </div>
  );
}
