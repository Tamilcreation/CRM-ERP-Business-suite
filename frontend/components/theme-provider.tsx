"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";

import {
  applyThemeToDocument,
  readThemePreference,
  resolveTheme,
  writeThemePreference,
  type ResolvedTheme,
  type ThemePreference,
} from "@/lib/theme";

export interface ThemeContextValue {
  theme: ThemePreference;
  resolvedTheme: ResolvedTheme;
  setTheme: (next: ThemePreference) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<ThemePreference>("system");
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>("light");
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    const initial = readThemePreference();
    setThemeState(initial);
    setResolvedTheme(applyThemeToDocument(initial));
    setMounted(true);
  }, []);

  useEffect(() => {
    if (!mounted) return;
    setResolvedTheme(applyThemeToDocument(theme));
    if (theme !== "system" || typeof window === "undefined") return;

    const media = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!media) return;

    const handleChange = () => {
      setResolvedTheme(applyThemeToDocument("system"));
    };
    media.addEventListener("change", handleChange);
    return () => media.removeEventListener("change", handleChange);
  }, [mounted, theme]);

  const setTheme = useCallback((next: ThemePreference) => {
    setThemeState(next);
    writeThemePreference(next);
    setResolvedTheme(applyThemeToDocument(next));
  }, []);

  return (
    <ThemeContext.Provider value={{ theme, resolvedTheme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const context = useContext(ThemeContext);
  const [fallbackTheme, setFallbackTheme] = useState<ThemePreference>("system");

  const setFallback = useCallback((next: ThemePreference) => {
    setFallbackTheme(next);
    writeThemePreference(next);
    applyThemeToDocument(next);
  }, []);

  if (context) {
    return context;
  }

  return {
    theme: fallbackTheme,
    resolvedTheme: resolveTheme(fallbackTheme),
    setTheme: setFallback,
  };
}
