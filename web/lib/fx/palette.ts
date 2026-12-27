/** Theme values for canvases and charts, which can't read Tailwind classes. Same colours as globals.css. */
export function isDark(): boolean {
  const theme = document.documentElement.dataset.theme;
  if (theme === "dark") return true;
  if (theme === "light") return false;
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

export interface ChartPalette {
  text: string;
  grid: string;
  crosshair: string;
  label: string;
  up: string;
  down: string;
  upVol: string;
  downVol: string;
}

const DARK: ChartPalette = {
  text: "#93a0b4",
  grid: "rgba(130,160,205,0.07)",
  crosshair: "#4fe3ff",
  label: "#0d52bf",
  up: "#3ddc97",
  down: "#ff7a7a",
  upVol: "rgba(61,220,151,0.28)",
  downVol: "rgba(255,122,122,0.28)",
};
const LIGHT: ChartPalette = {
  text: "#48546a",
  grid: "rgba(44,54,71,0.08)",
  crosshair: "#1169ee",
  label: "#0d52bf",
  up: "#0a6f40",
  down: "#b52626",
  upVol: "rgba(11,127,73,0.28)",
  downVol: "rgba(198,47,47,0.28)",
};

export const chartPalette = (dark: boolean): ChartPalette => (dark ? DARK : LIGHT);

/** Calls back when the theme button or the system theme changes. Returns the clean-up. */
export function onThemeChange(changed: () => void): () => void {
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  media.addEventListener("change", changed);
  window.addEventListener("themechange", changed);
  return () => {
    media.removeEventListener("change", changed);
    window.removeEventListener("themechange", changed);
  };
}

/** Chart options that follow the theme. The background is clear, so the panel shows through. */
export function chartLook(lib: typeof import("lightweight-charts")) {
  const c = chartPalette(isDark());
  const line = { color: c.crosshair, labelBackgroundColor: c.label };
  return {
    layout: { background: { type: lib.ColorType.Solid, color: "transparent" }, textColor: c.text, attributionLogo: true },
    grid: { vertLines: { color: c.grid }, horzLines: { color: c.grid } },
    crosshair: { vertLine: line, horzLine: line },
  };
}
