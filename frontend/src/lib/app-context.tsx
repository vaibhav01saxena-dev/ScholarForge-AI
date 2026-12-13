"use client";

/**
 * Theme + toast application context.
 * Theme selection lives EXCLUSIVELY in Settings -> Appearance.
 * Supports "midnight" (default), "light", and "system".
 */

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";

export type ThemePreference = "midnight" | "light" | "system";
export type ResolvedTheme = "midnight" | "light";

interface AppState {
  theme: ThemePreference;
  resolvedTheme: ResolvedTheme;
  setTheme: (t: ThemePreference) => void;
  toast: string | null;
  showToast: (msg: string) => void;
}

const Ctx = createContext<AppState>({
  theme: "midnight",
  resolvedTheme: "midnight",
  setTheme: () => {},
  toast: null,
  showToast: () => {},
});

const THEME_EVENT = "sf-theme-change";

function subscribeTheme(cb: () => void): () => void {
  const onStorage = (e: StorageEvent) => {
    if (e.key === "sf-theme") cb();
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener(THEME_EVENT, cb);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(THEME_EVENT, cb);
  };
}

function getThemeSnapshot(): ThemePreference {
  try {
    const saved = localStorage.getItem("sf-theme") as ThemePreference | null;
    if (saved === "midnight" || saved === "light" || saved === "system") {
      return saved;
    }
  } catch {
    // ignore
  }
  return "midnight";
}

function getThemeServerSnapshot(): ThemePreference {
  return "midnight";
}

function subscribeSystemDark(cb: () => void): () => void {
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  mq.addEventListener("change", cb);
  return () => mq.removeEventListener("change", cb);
}

function getSystemDarkSnapshot(): boolean {
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function getSystemDarkServerSnapshot(): boolean {
  return true;
}

export function AppProvider({ children }: { children: React.ReactNode }) {
  const theme = useSyncExternalStore(subscribeTheme, getThemeSnapshot, getThemeServerSnapshot);
  const systemDark = useSyncExternalStore(
    subscribeSystemDark,
    getSystemDarkSnapshot,
    getSystemDarkServerSnapshot,
  );
  const [toast, setToast] = useState<string | null>(null);

  const resolvedTheme: ResolvedTheme =
    theme === "system" ? (systemDark ? "midnight" : "light") : theme;

  useEffect(() => {
    document.documentElement.dataset.theme = resolvedTheme;
    document.documentElement.classList.toggle("dark", resolvedTheme === "midnight");
  }, [resolvedTheme]);

  const setTheme = useCallback((t: ThemePreference) => {
    try {
      localStorage.setItem("sf-theme", t);
      window.dispatchEvent(new Event(THEME_EVENT));
    } catch {
      // ignore
    }
  }, []);
  const showToast = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(null), 2800);
  }, []);

  return (
    <Ctx.Provider value={{ theme, resolvedTheme, setTheme, toast, showToast }}>
      {children}
      {toast ? (
        <div className="toast" role="status">
          <span className="dot" />
          {toast}
        </div>
      ) : null}
    </Ctx.Provider>
  );
}

export const useApp = () => useContext(Ctx);
