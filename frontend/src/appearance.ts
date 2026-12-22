import { useState } from "react";

/** Light, dark, or the same as the computer. The page is light until a handler
 * chooses otherwise. index.html sets the saved choice on the page before its first
 * paint, so the page never flashes the other way. */
export type Appearance = "light" | "dark" | "system";

export const APPEARANCE_KEY = "undercover-appearance";

export const appearanceLabels: Record<Appearance, string> = {
  light: "Light",
  dark: "Dark",
  system: "Same as the computer",
};

export function savedAppearance(): Appearance {
  const saved = localStorage.getItem(APPEARANCE_KEY);
  return saved === "dark" || saved === "system" ? saved : "light";
}

/** Set the page's appearance and remember it in this browser. */
export function applyAppearance(appearance: Appearance) {
  const root = document.documentElement;
  if (appearance === "light") {
    delete root.dataset.appearance;
    localStorage.removeItem(APPEARANCE_KEY);
  } else {
    root.dataset.appearance = appearance;
    localStorage.setItem(APPEARANCE_KEY, appearance);
  }
}

export function useAppearance() {
  const [appearance, setAppearance] = useState(savedAppearance);
  return [
    appearance,
    (next: Appearance) => {
      applyAppearance(next);
      setAppearance(next);
    },
  ] as const;
}
