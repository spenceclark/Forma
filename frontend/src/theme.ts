/**
 * Forma's look: one light and one dark theme for OpenUI's ThemeProvider. Every running app is
 * themed at render time from these tokens, so saved bundles change look without a rebuild.
 *
 * Fonts are bundled (npm @fontsource-variable/*, served from our own origin; the CSP allows no
 * other font source). Chart colours are the dataviz reference categorical palette, validated in
 * both modes, in an order chosen for OpenUI's middle-out pick (getDistributedColors): one series
 * gets blue, two get orange and aqua, and every series count from 2 to 8 passes the validator's
 * adjacent-pair CVD and normal-vision checks against the card surfaces below.
 */
import "@fontsource-variable/inter/wght.css";
import "@fontsource-variable/bricolage-grotesque/wght.css";
import { createTheme, defaultDarkTheme, defaultLightTheme, type Theme } from "@openuidev/react-ui";

const BODY = '"Inter Variable", "Inter", system-ui, sans-serif';
const HEADING = '"Bricolage Grotesque Variable", "Inter Variable", system-ui, sans-serif';
const UPSTREAM_FAMILY = '"Inter", sans-serif';

/** Light / dark steps of the same eight hues, in the order described above. */
const CHART_LIGHT = ["#008a17", "#ec4647", "#6a4ce2", "#f47230", "#257de0", "#00b894", "#f2a600", "#ee7fac"];
const CHART_DARK = ["#0aac23", "#eb6263", "#9887ef", "#e76624", "#338ced", "#00a888", "#d28e05", "#e24d8b"];

/**
 * OpenUI bakes the family into every composite `font` token (textBody*, textHeading*, ...), so
 * swapping fontBody alone changes nothing; rewrite the family inside each token instead.
 */
function withFonts(base: Theme): Theme {
  const out: Record<string, string> = {};
  for (const [key, value] of Object.entries(base)) {
    if (typeof value !== "string" || !value.includes(UPSTREAM_FAMILY)) continue;
    const family = key === "fontHeading" || key.startsWith("textHeading") ? HEADING : BODY;
    out[key] = value.split(UPSTREAM_FAMILY).join(family);
  }
  return out as Theme;
}

const accent = (l: number, alpha = 1) => `oklch(${l} 0.2 277 / ${alpha})`;

export const lightTheme: Theme = createTheme({
  ...withFonts(defaultLightTheme),
  background: "oklch(0.972 0.006 285 / 1)",
  foreground: "#ffffff",
  popoverBackground: "#ffffff",
  textBrand: accent(0.5),
  textNeutralLink: accent(0.5),
  interactiveAccentDefault: accent(0.5),
  interactiveAccentHover: accent(0.45),
  interactiveAccentPressed: accent(0.4),
  interactiveAccentDisabled: accent(0.5, 0.4),
  borderAccent: accent(0.5, 0.35),
  borderAccentEmphasis: accent(0.5, 0.7),
  borderAccentSelected: accent(0.5),
  borderInteractiveSelected: accent(0.5),
  defaultChartPalette: CHART_LIGHT,
});

export const darkTheme: Theme = createTheme({
  ...withFonts(defaultDarkTheme),
  background: "#121217",
  foreground: "#1a1a21",
  popoverBackground: "#22222b",
  textBrand: accent(0.72),
  textNeutralLink: accent(0.76),
  interactiveAccentDefault: accent(0.56),
  interactiveAccentHover: accent(0.62),
  interactiveAccentPressed: accent(0.5),
  interactiveAccentDisabled: accent(0.56, 0.4),
  borderAccent: accent(0.66, 0.35),
  borderAccentEmphasis: accent(0.66, 0.7),
  borderAccentSelected: accent(0.66),
  borderInteractiveSelected: accent(0.66),
  defaultChartPalette: CHART_DARK,
});

/** A stable accent for an app, from its id: used for the Library tile and the switcher dot. */
export function appHue(appId: string): number {
  let h = 2166136261;
  for (let i = 0; i < appId.length; i++) h = Math.imul(h ^ appId.charCodeAt(i), 16777619);
  return (h >>> 0) % 360;
}
