import { useCallback, useEffect, useState } from "react";

export type ThemeName = "paper" | "night";

const STORAGE_KEY = "vigil-theme";

function readStoredTheme(): ThemeName | null {
  try {
    const value = localStorage.getItem(STORAGE_KEY);
    if (value === "paper" || value === "night") {
      return value;
    }
  } catch {
    return null;
  }
  return null;
}

function preferredTheme(): ThemeName {
  const stored = readStoredTheme();
  if (stored) {
    return stored;
  }
  if (window.matchMedia("(prefers-color-scheme: dark)").matches) {
    return "night";
  }
  return "paper";
}

export function useTheme(): { theme: ThemeName; toggle: () => void } {
  const [theme, setTheme] = useState<ThemeName>(() => preferredTheme());

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      /* private mode */
    }
  }, [theme]);

  const toggle = useCallback(() => {
    setTheme((current) => (current === "paper" ? "night" : "paper"));
  }, []);

  return { theme, toggle };
}
