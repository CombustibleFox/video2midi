import { themeColor } from "./themes";

/**
 * Theme colours for the tracks. Tracks are ordered from lowest to highest, so with two tracks
 * the first is the left hand and the second the right hand.
 */
const EXTRA = ["#f59f00", "#e64980", "#7950f2", "#15aabf", "#82c91e", "#fd7e14"];

export function trackVar(i: number, count: number): string {
  if (count === 1) return "var(--right)";
  if (i === 0) return "var(--left)";
  if (i === 1) return "var(--right)";
  return EXTRA[(i - 2) % EXTRA.length];
}

/** The same colours as values, for drawing on a canvas. */
export function trackColors(count: number): string[] {
  const left = themeColor("--left", "#5b9dff");
  const right = themeColor("--right", "#4cc38a");
  return Array.from({ length: count }, (_, i) => (count === 1 ? right : i === 0 ? left : i === 1 ? right : EXTRA[(i - 2) % EXTRA.length]));
}
