import { useCallback, useLayoutEffect, useState } from "react";

export type ThemeId = "midnight" | "daylight" | "paper" | "neon" | "roadtrip" | "seaside" | "fox" | "fennec";

export interface ThemeInfo {
  id: ThemeId;
  label: string;
  /** background, surface, accent, right hand, left hand - for the little preview chip */
  swatch: [string, string, string, string, string];
  playful?: "car" | "fish" | "fox" | "fennec";
}

export const THEMES: ThemeInfo[] = [
  { id: "midnight", label: "Dark", swatch: ["#0c1b2a", "#142b3e", "#5ce0d2", "#ffd24a", "#ffffff"] },
  { id: "daylight", label: "Light", swatch: ["#eaf4f6", "#ffffff", "#0b7a70", "#ffd24a", "#0c1b2a"] },
  { id: "paper", label: "Sheet music", swatch: ["#f4ecd8", "#fbf6e8", "#8b2e2e", "#2f7a4f", "#2b4c7e"] },
  { id: "neon", label: "Neon", swatch: ["#07060d", "#120f1f", "#ff3ea5", "#39ffb0", "#38b6ff"] },
  { id: "roadtrip", label: "Road trip", swatch: ["#8fd8ff", "#ffffff", "#7a3fc0", "#3fbf3f", "#2f7bff"], playful: "car" },
  { id: "seaside", label: "Seaside", swatch: ["#0a7aa8", "#e9fbff", "#ff8f1f", "#ffd23f", "#6fe3ff"], playful: "fish" },
  { id: "fox", label: "Fox", swatch: ["#ffb26b", "#fff4e0", "#e8590c", "#ff9f43", "#5cc2a6"], playful: "fox" },
  { id: "fennec", label: "Fennec", swatch: ["#b9a3dc", "#fff9ee", "#e85d75", "#1aa39a", "#ffc23d"], playful: "fennec" },
];

const KEY = "v2m-theme-2";
const OLD_KEY = "v2m-theme"; // before the dark theme became the default: it held light or dark even if nobody chose one

function initial(): ThemeId {
  try {
    const known = (id: string | null) => THEMES.find((t) => t.id === id)?.id;
    const saved = known(localStorage.getItem(KEY));
    if (saved) return saved;
    const old = known(localStorage.getItem(OLD_KEY));
    if (old && old !== "midnight" && old !== "daylight") return old;
  } catch {
    /* storage can be unavailable */
  }
  return "midnight";
}

/** The selected theme, remembered between visits and applied to the page as data-theme. */
export function useTheme(): [ThemeInfo, (id: ThemeId) => void] {
  const [id, setId] = useState<ThemeId>(initial);
  // layout effect: the colours must be in place before child components (the piano roll) read them
  useLayoutEffect(() => {
    document.documentElement.dataset.theme = id;
    document.documentElement.dataset.playful = THEMES.find((t) => t.id === id)?.playful ? "yes" : "no";
    try {
      localStorage.setItem(KEY, id);
    } catch {
      /* ignore */
    }
  }, [id]);
  const set = useCallback((next: ThemeId) => setId(next), []);
  return [THEMES.find((t) => t.id === id)!, set];
}

/** Read a CSS variable of the active theme, e.g. for drawing on a canvas. */
export const themeColor = (name: string, fallback: string) =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
