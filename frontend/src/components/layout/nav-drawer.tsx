"use client";

/**
 * Global navigation — auto-hide overlay drawer.
 * - Collapsed by default: subtle trigger in the upper-left corner.
 * - Desktop: hover opens, cursor-leave closes (140ms grace), click toggles, pin keeps open.
 * - Keyboard: Enter/Space opens, Escape closes, Tab navigates items.
 * - Mobile: scrim + overlay drawer, tap to dismiss.
 * - Overlays the workspace; never resizes the writing studio.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  IconCamera,
  IconClose,
  IconDocs,
  IconEdit,
  IconExport,
  IconHome,
  IconMenu,
  IconPaper,
  IconPin,
  IconReferences,
  IconReport,
  IconSettings,
} from "@/lib/icons";

const NAV = [
  { href: "/", label: "Home", icon: IconHome },
  { href: "/project-report", label: "Project Reports", icon: IconReport },
  { href: "/research-paper", label: "Research Papers", icon: IconPaper },
  { href: "/studio", label: "Document Review Studio", icon: IconEdit },
  { href: "/documents", label: "My Documents", icon: IconDocs },
  { href: "/references", label: "Reference Library", icon: IconReferences },
  { href: "/screenshots", label: "Screenshot Library", icon: IconCamera },
  { href: "/export", label: "Export & Validation", icon: IconExport },
  { href: "/settings", label: "Settings", icon: IconSettings },
];

export function NavDrawer() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const hideTimer = useRef<number | undefined>(undefined);
  const hoverOpenedAt = useRef<number>(0);

  const show = useCallback(() => {
    window.clearTimeout(hideTimer.current);
    if (!open) {
      hoverOpenedAt.current = Date.now();
    }
    setOpen(true);
  }, [open]);

  const scheduleHide = useCallback(() => {
    if (pinned) return;
    window.clearTimeout(hideTimer.current);
    hideTimer.current = window.setTimeout(() => {
      hoverOpenedAt.current = 0;
      setOpen(false);
    }, 140);
  }, [pinned]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const handleLinkClick = () => {
    if (!pinned) setOpen(false);
  };

  return (
    <>
      <button
        type="button"
        aria-label="Toggle navigation"
        aria-expanded={open}
        onMouseEnter={show}
        onMouseLeave={scheduleHide}
        onClick={() => {
          const recentlyHovered = Date.now() - hoverOpenedAt.current < 500;
          hoverOpenedAt.current = 0;
          if (recentlyHovered) {
            setOpen(true);
            return;
          }
          setOpen((v) => !v);
        }}
        className="btn-icon fixed left-[14px] top-[12px] z-[120]"
        style={{
          width: 36,
          height: 36,
          background: open ? "transparent" : "var(--surface-2)",
          border: "1px solid var(--line)",
          color: "var(--text-dim)",
        }}
      >
        {open ? <IconClose size={15} /> : <IconMenu size={16} />}
      </button>

      {open ? (
        <div
          className="fixed inset-0 z-[100] md:hidden"
          style={{ background: "rgba(8,7,12,0.42)" }}
          onClick={() => setOpen(false)}
          aria-hidden="true"
        />
      ) : null}

      <nav
        aria-label="Primary"
        onMouseEnter={show}
        onMouseLeave={scheduleHide}
        className="fixed left-0 top-0 z-[110] flex h-full flex-col"
        style={{
          width: open ? 244 : 0,
          background: "var(--surface)",
          borderRight: open ? "1px solid var(--line)" : "none",
          overflow: "hidden",
          transition: "width 0.24s cubic-bezier(0.2,0.8,0.2,1)",
          boxShadow: open ? "var(--shadow-2)" : "none",
        }}
      >
        <div style={{ width: 244, height: "100%" }} className="flex flex-col">
          <div
            className="flex h-[64px] items-center pl-[58px] pr-5"
            style={{ borderBottom: "1px solid var(--line)" }}
          >
            <div>
              <div className="text-[13px] font-semibold tracking-[0.08em]">
                SCHOLARFORGE
              </div>
              <div
                className="mono text-[8px] uppercase tracking-[0.18em]"
                style={{ color: "var(--text-faint)" }}
              >
                Academic documentation
              </div>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto py-3">
            {NAV.map(({ href, label, icon: Icon }) => {
              const active =
                href === "/"
                  ? pathname === "/"
                  : pathname.startsWith(href) ||
                    (href === "/project-report" && pathname.startsWith("/reports")) ||
                    (href === "/research-paper" && pathname.startsWith("/papers"));
              return (
                <Link
                  key={href}
                  href={href}
                  onClick={handleLinkClick}
                  aria-current={active ? "page" : undefined}
                  className="mx-2 flex items-center gap-3 rounded-lg px-3 transition-colors"
                  style={{
                    height: 40,
                    fontSize: 13,
                    color: active ? "var(--accent)" : "var(--text-dim)",
                    background: active ? "var(--accent-soft)" : "transparent",
                    fontWeight: active ? 600 : 400,
                  }}
                >
                  <Icon size={17} />
                  {label}
                </Link>
              );
            })}
          </div>

          <div
            className="flex items-center justify-between px-4 py-3"
            style={{ borderTop: "1px solid var(--line)" }}
          >
            <span
              className="mono text-[8px] uppercase tracking-[0.16em]"
              style={{ color: "var(--text-faint)" }}
            >
              ScholarForge AI
            </span>
            <button
              type="button"
              onClick={() => setPinned((v) => !v)}
              aria-pressed={pinned}
              aria-label="Pin navigation open"
              title={pinned ? "Unpin navigation" : "Pin navigation open"}
              className="btn-icon"
              style={{
                width: 30,
                height: 30,
                color: pinned ? "var(--accent)" : "var(--text-faint)",
              }}
            >
              <IconPin size={15} />
            </button>
          </div>
        </div>
      </nav>
    </>
  );
}
