"use client";

import { useRef, type ReactNode } from "react";

const PULL = 0.18;

/** Lets the one main button of a page lean a few pixels towards the mouse. */
export function Magnetic({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLSpanElement>(null);
  return (
    <span
      ref={ref}
      className="inline-block transition-transform duration-300 ease-mech motion-reduce:transform-none!"
      onPointerMove={(e) => {
        if (e.pointerType !== "mouse" || !ref.current) return;
        const box = e.currentTarget.getBoundingClientRect();
        const x = (e.clientX - box.left - box.width / 2) * PULL;
        const y = (e.clientY - box.top - box.height / 2) * PULL;
        ref.current.style.transform = `translate(${x}px, ${y}px)`;
      }}
      onPointerLeave={() => {
        if (ref.current) ref.current.style.transform = "";
      }}
    >
      {children}
    </span>
  );
}
