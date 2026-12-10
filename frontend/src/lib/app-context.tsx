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

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [theme, setThemeState] = useState<ThemePreference>(() => {
    if (typeof window === "undefined") return "midnight";
    try {
      const saved = localStorage.getItem("sf-theme") as ThemePreference | null;
      if (saved === "midnight" || saved === "light" || saved === "system") {
        return saved;
      }
    } catch {
      // ignore
    }
    return "midnight";
  });

  const [systemDark, setSystemDark] = useState<boolean>(true);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const update = () => setSystemDark(mq.matches);
    update();
    mq.addEventListener("change", update);
    return () => mq.removeEventListener("change", update);
  }, []);

  const resolvedTheme: ResolvedTheme =
    theme === "system" ? (systemDark ? "midnight" : "light") : theme;

  useEffect(() => {
    document.documentElement.dataset.theme = resolvedTheme;
    document.documentElement.classList.toggle("dark", resolvedTheme === "midnight");
    try {
      localStorage.setItem("sf-theme", theme);
    } catch {
      // ignore
    }
  }, [theme, resolvedTheme]);

  const setTheme = useCallback((t: ThemePreference) => setThemeState(t), []);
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
