"use client";

/**
 * App shell: auto-hide navigation drawer + slim top bar.
 * The drawer overlays content so the writing workspace is never resized.
 * Intentionally contains NO theme toggle — appearance lives in Settings -> Appearance only.
 */

import React from "react";
import { usePathname } from "next/navigation";
import { NavDrawer } from "./nav-drawer";
import { connect, serviceState, serviceText, subscribeService } from "@/lib/connection";
import { cancelPageReads } from "@/lib/transport";

const TITLES: Record<string, { crumb: string; title: string }> = {
  "/": { crumb: "Studio", title: "Home" },
  "/project-report": { crumb: "Workspaces", title: "Project Report" },
  "/reports": { crumb: "Workspaces", title: "Project Report" },
  "/research-paper": { crumb: "Workspaces", title: "Research Paper" },
  "/papers": { crumb: "Workspaces", title: "Research Paper" },
  "/studio": { crumb: "Documents", title: "Document Review Studio" },
  "/documents": { crumb: "Library", title: "My Documents" },
  "/references": { crumb: "Library", title: "Reference Library" },
  "/screenshots": { crumb: "Library", title: "Screenshot Library" },
  "/export": { crumb: "Output", title: "Export & Validation" },
  "/settings": { crumb: "Studio", title: "Settings" },
};

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const normalizedPath = pathname.replace(/\/+$/, "") || "/";
  const svc = React.useSyncExternalStore(subscribeService, serviceState, () => "connecting" as const);
  const prevPathRef = React.useRef<string>(normalizedPath);

  React.useEffect(() => {
    if (prevPathRef.current !== normalizedPath) {
      cancelPageReads(normalizedPath);
      prevPathRef.current = normalizedPath;
    }
    const routeMeta = TITLES[normalizedPath] ?? { crumb: "Studio", title: "ScholarForge" };
    if (typeof document !== "undefined") {
      document.title = `${routeMeta.title} — ScholarForge AI`;
    }
  }, [normalizedPath]);

  if (normalizedPath === "/login") {
    return <div className="relative z-[1] min-h-screen">{children}</div>;
  }

  const meta = TITLES[normalizedPath] ?? { crumb: "Studio", title: "ScholarForge" };

  return (
    <div className="relative z-[1] flex min-h-screen flex-col">
      <NavDrawer />
      <header
        className="sticky top-0 z-[80] flex h-[58px] items-center gap-3 px-5 md:px-7"
        style={{
          borderBottom: "1px solid var(--line)",
          background: "var(--topbar-bg)",
          backdropFilter: "blur(10px)",
        }}
      >
        <span style={{ width: 40 }} />
        <div className="flex min-w-0 items-baseline gap-3">
          <span
            className="mono text-[8.5px] uppercase tracking-[0.16em]"
            style={{ color: "var(--text-faint)" }}
          >
            {meta.crumb}
          </span>
          <span className="dot" style={{ background: "var(--text-faint)" }} />
          <span className="truncate text-[13px] font-medium">{meta.title}</span>
        </div>
      </header>

      <main className="min-w-0 flex-1 overflow-x-hidden px-4 py-7 sm:px-8 lg:px-10">
        <div className="mx-auto w-full max-w-[1240px]">
          {svc !== "ready" ? (
            <div
              role="status"
              className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-md border px-4 py-2.5 text-xs"
              style={{
                borderColor: svc === "unavailable" || svc === "configuration" ? "var(--warn)" : "var(--line)",
                background: "var(--surface)",
                color: svc === "unavailable" || svc === "configuration" ? "var(--warn)" : "var(--text-dim)",
              }}
            >
              <span>{serviceText[svc]}</span>
              {svc === "unavailable" || svc === "configuration" ? (
                <button type="button" className="btn btn-sm btn-outline" onClick={() => connect()}>
                  Retry connection
                </button>
              ) : null}
            </div>
          ) : null}
          {children}
        </div>
      </main>
    </div>
  );
}
