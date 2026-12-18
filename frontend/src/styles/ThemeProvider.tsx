import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { DEFAULT_THEME, isThemeId, themeById, type ThemeDefinition, type ThemeId } from "./themes";

const STORAGE_KEY = "agentos.theme";

/** Resolves the theme from `?theme=`, then the saved preference, then the product default. */
export function resolveInitialTheme(): ThemeId {
  const fromUrl = new URLSearchParams(window.location.search).get("theme");
  if (isThemeId(fromUrl)) {
    safeStore(fromUrl);
    return fromUrl;
  }
  const saved = safeRead();
  return isThemeId(saved) ? saved : DEFAULT_THEME;
}

export function applyTheme(id: ThemeId): void {
  document.documentElement.dataset.theme = id;
}

function safeRead(): string | null {
  try {
    return window.localStorage.getItem(STORAGE_KEY);
  } catch {
    return null;
  }
}

function safeStore(id: ThemeId): void {
  try {
    window.localStorage.setItem(STORAGE_KEY, id);
  } catch {
    // Storage can be unavailable (private mode); the theme still applies for this page.
  }
}

interface ThemeContextValue {
  theme: ThemeDefinition;
  setTheme: (id: ThemeId) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

export function ThemeProvider({ children, initial }: { children: ReactNode; initial?: ThemeId }) {
  const [id, setId] = useState<ThemeId>(() => initial ?? resolveInitialTheme());
  const setTheme = useCallback((next: ThemeId) => {
    applyTheme(next);
    safeStore(next);
    setId(next);
  }, []);
  const value = useMemo(() => ({ theme: themeById(id), setTheme }), [id, setTheme]);
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}

export function useTheme(): ThemeContextValue {
  const value = useContext(ThemeContext);
  if (!value) throw new Error("useTheme must be used inside ThemeProvider");
  return value;
}
