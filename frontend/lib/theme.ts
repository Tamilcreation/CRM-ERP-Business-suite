export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "bs_theme";
export const THEME_COOKIE_NAME = "bs_theme";

export function isValidThemePreference(value: unknown): value is ThemePreference {
  return value === "light" || value === "dark" || value === "system";
}

export function readThemePreference(): ThemePreference {
  if (typeof window === "undefined") {
    return "system";
  }

  try {
    const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (isValidThemePreference(stored)) {
      return stored;
    }
  } catch {
    // Storage may be restricted by browser privacy settings.
  }

  try {
    const escaped = THEME_COOKIE_NAME.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const match = document.cookie.match(new RegExp(`(?:^|; )${escaped}=([^;]*)`));
    const cookieVal = match?.[1] ? decodeURIComponent(match[1]) : null;
    if (isValidThemePreference(cookieVal)) {
      return cookieVal;
    }
  } catch {
    // Cookie read failure falls back safely to system preference.
  }

  return "system";
}

export function writeThemePreference(mode: ThemePreference): void {
  if (typeof window === "undefined") return;

  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, mode);
  } catch {
    // Ignore storage quota or security errors.
  }

  try {
    document.cookie = `${THEME_COOKIE_NAME}=${encodeURIComponent(mode)}; Path=/; Max-Age=31536000; SameSite=Lax`;
  } catch {
    // Ignore cookie errors in restricted contexts.
  }
}

export function resolveTheme(mode: ThemePreference): ResolvedTheme {
  if (mode === "dark") return "dark";
  if (mode === "light") return "light";

  if (typeof window === "undefined") return "light";
  try {
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  } catch {
    return "light";
  }
}

export function applyThemeToDocument(mode: ThemePreference): ResolvedTheme {
  const resolved = resolveTheme(mode);
  if (typeof document !== "undefined") {
    const root = document.documentElement;
    root.classList.toggle("dark", resolved === "dark");
    root.style.colorScheme = resolved;
    root.dataset.theme = mode;
  }
  return resolved;
}

export const THEME_INIT_SCRIPT = `(function(){try{var k=${JSON.stringify(THEME_STORAGE_KEY)};var m=null;try{m=window.localStorage.getItem(k)}catch(e){}if(m!=="light"&&m!=="dark"&&m!=="system"){var match=document.cookie.match(/(?:^|; )${THEME_COOKIE_NAME}=([^;]*)/);m=match?decodeURIComponent(match[1]):"system"}if(m!=="light"&&m!=="dark"&&m!=="system"){m="system"}var d=m==="dark"||(m==="system"&&window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches);var r=document.documentElement;r.classList.toggle("dark",Boolean(d));r.style.colorScheme=d?"dark":"light";r.dataset.theme=m}catch(e){}})();`;
