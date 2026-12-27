import { cx } from "@/lib/classes";

/** The plates of the mark: a shield of three machined parts around a rising bar. */
const PLATES = [
  { d: "M20 2 34.5 7.5V15H28V11.6L20 8.6Z", from: ["10px", "-8px", "24deg"] },
  { d: "M20 2 5.5 7.5V21.5C5.5 29.6 11.4 35.4 18.6 38V31.2C14.6 29.2 12 25.8 12 21V11.6L20 8.6Z", from: ["-12px", "4px", "-20deg"] },
  { d: "M34.5 18.5V21.5C34.5 29.6 28.6 35.4 21.4 38V31.2C25 29.4 27.4 26.4 27.9 22.4H22V18.5Z", from: ["8px", "10px", "18deg"] },
] as const;

/** The GIS mark. Its plates lock together when it first appears. Decorative: pair it with text. */
export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 40 40" aria-hidden className={cx("shrink-0", className)}>
      {PLATES.map(({ d, from: [x, y, r] }, i) => (
        <path
          key={d}
          d={d}
          className={i === 2 ? "fill-brand-500" : "fill-slate-700 dark:fill-slate-200"}
          style={
            {
              "--px": x,
              "--py": y,
              "--pr": r,
              transformOrigin: "center",
              animation: `plate-in 760ms var(--ease-servo) ${i * 90}ms backwards`,
            } as React.CSSProperties
          }
        />
      ))}
      <path d="M15.2 16.5h2.6v10.4l-2.6-2.4z" className="fill-ion" />
    </svg>
  );
}

/** The name in the display face. */
export function LogoText({ children, className }: { children: React.ReactNode; className?: string }) {
  return <span className={cx("font-display font-semibold tracking-wide", className)}>{children}</span>;
}
