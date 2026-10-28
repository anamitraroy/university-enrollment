import { useEffect, useState } from "react";

/** Chart colors resolved from CSS custom properties.
 *
 * SVG presentation attributes (which Recharts writes) do not resolve var(), so the
 * values are read from the stylesheet and re-read when the color scheme changes.
 */
export interface ChartTheme {
  series1: string;
  series2: string;
  reference: string;
  grid: string;
  axis: string;
  muted: string;
  surface: string;
}

const TOKENS: Record<keyof ChartTheme, string> = {
  series1: "--series-1",
  series2: "--series-2",
  reference: "--chart-reference",
  grid: "--chart-grid",
  axis: "--chart-axis",
  muted: "--text-muted",
  surface: "--surface-1",
};

function read(): ChartTheme {
  const style = getComputedStyle(document.documentElement);
  const entries = Object.entries(TOKENS).map(([key, token]) => [key, style.getPropertyValue(token).trim()]);
  return Object.fromEntries(entries) as ChartTheme;
}

export function useChartTheme(): ChartTheme {
  const [theme, setTheme] = useState<ChartTheme>(read);
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setTheme(read());
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return theme;
}
