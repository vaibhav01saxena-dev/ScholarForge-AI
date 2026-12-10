/**
 * Lightweight original SVG icon set for ScholarForge.
 * Stroke-based, 24px grid, inherits currentColor.
 */

import React from 'react';

type P = { size?: number; className?: string; style?: React.CSSProperties };

function Svg({ size = 18, className, style, children }: P & { children: React.ReactNode }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      style={style}
      aria-hidden="true"
    >
      {children}
    </svg>
  );
}

export const IconHome = (p: P) => (
  <Svg {...p}><path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-5v-6h-4v6H5a1 1 0 0 1-1-1z" /></Svg>
);
export const IconReport = (p: P) => (
  <Svg {...p}><rect x="3" y="6" width="18" height="13" rx="2" /><path d="M8 6V4.5A1.5 1.5 0 0 1 9.5 3h5A1.5 1.5 0 0 1 16 4.5V6" /><path d="M8 13h8M8 16h5" /></Svg>
);
export const IconPaper = (p: P) => (
  <Svg {...p}><path d="M6 3h9l4 4v14H6z" /><path d="M15 3v4h4" /><path d="M9 12h7M9 15.5h7M9 8.5h3" /></Svg>
);
export const IconDocs = (p: P) => (
  <Svg {...p}><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z" /><path d="M4 20.5A2.5 2.5 0 0 1 6.5 18H20" /></Svg>
);
export const IconReferences = (p: P) => (
  <Svg {...p}><path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z" /><path d="M8 8h8M8 12h8M8 16h5" /></Svg>
);
export const IconCamera = (p: P) => (
  <Svg {...p}><rect x="3" y="7" width="18" height="13" rx="2" /><circle cx="12" cy="13.5" r="3.4" /><path d="M9 7l1.5-2.5h3L15 7" /></Svg>
);
export const IconExport = (p: P) => (
  <Svg {...p}><path d="M4 12v7a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-7" /><path d="M16 6l-4-4-4 4M12 2v13" /></Svg>
);
export const IconSettings = (p: P) => (
  <Svg {...p}><circle cx="12" cy="12" r="3.2" /><path d="M19 12a7 7 0 0 0-.1-1.2l2-1.5-2-3.4-2.3 1a7 7 0 0 0-2-1.2L14.2 3h-4.4l-.4 2.7a7 7 0 0 0-2 1.2l-2.3-1-2 3.4 2 1.5a7 7 0 0 0 0 2.4l-2 1.5 2 3.4 2.3-1a7 7 0 0 0 2 1.2l.4 2.7h4.4l.4-2.7a7 7 0 0 0 2-1.2l2.3 1 2-3.4-2-1.5c.06-.4.1-.8.1-1.2Z" /></Svg>
);
export const IconMenu = (p: P) => (
  <Svg {...p}><path d="M4 6h16M4 12h16M4 18h16" /></Svg>
);
export const IconClose = (p: P) => (
  <Svg {...p}><path d="M6 6l12 12M18 6 6 18" /></Svg>
);
export const IconPin = (p: P) => (
  <Svg {...p}><path d="M9 4h6l-1 6 3 3H7l3-3z" /><path d="M12 13v7" /></Svg>
);
export const IconArrow = (p: P) => (
  <Svg {...p}><path d="M5 12h14M13 6l6 6-6 6" /></Svg>
);
export const IconPlus = (p: P) => (
  <Svg {...p}><path d="M12 5v14M5 12h14" /></Svg>
);
export const IconCheck = (p: P) => (
  <Svg {...p}><path d="M5 12.5 10 17.5 19 7" /></Svg>
);
export const IconSearch = (p: P) => (
  <Svg {...p}><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></Svg>
);
export const IconOutline = (p: P) => (
  <Svg {...p}><path d="M4 6h16M4 12h10M4 18h16" /></Svg>
);
export const IconPanel = (p: P) => (
  <Svg {...p}><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M15 4v16" /></Svg>
);
export const IconHistory = (p: P) => (
  <Svg {...p}><circle cx="12" cy="12" r="8.5" /><path d="M12 7v5l3.5 2" /></Svg>
);
export const IconRefresh = (p: P) => (
  <Svg {...p}><path d="M20 12a8 8 0 1 1-2.34-5.66" /><path d="M20 4v4h-4" /></Svg>
);
export const IconEye = (p: P) => (
  <Svg {...p}><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z" /><circle cx="12" cy="12" r="3" /></Svg>
);
export const IconEdit = (p: P) => (
  <Svg {...p}><path d="M12 20h9" /><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" /></Svg>
);
export const IconBold = (p: P) => (
  <Svg {...p}><path d="M7 5h6a3.5 3.5 0 1 1 0 7H7zM7 12h7a3.5 3.5 0 1 1 0 7H7z" /></Svg>
);
export const IconItalic = (p: P) => (
  <Svg {...p}><path d="M10 5h8M6 19h8M14.5 5 9.5 19" /></Svg>
);
export const IconQuote = (p: P) => (
  <Svg {...p}><path d="M5 7h6v6H5a4 4 0 0 1 0-8h1" /><path d="M15 7h6v6h-6a4 4 0 0 1 0-8h1" /></Svg>
);
export const IconHeading = (p: P) => (
  <Svg {...p}><path d="M6 4v16M18 4v16M6 12h12" /></Svg>
);
export const IconList = (p: P) => (
  <Svg {...p}><path d="M8 6h13M8 12h13M8 18h13" /><circle cx="4" cy="6" r="0.8" fill="currentColor" /><circle cx="4" cy="12" r="0.8" fill="currentColor" /><circle cx="4" cy="18" r="0.8" fill="currentColor" /></Svg>
);
export const IconWarn = (p: P) => (
  <Svg {...p}><path d="M12 3 2.5 20h19z" /><path d="M12 10v4M12 17.2v.1" /></Svg>
);
export const IconGithub = (p: P) => (
  <Svg {...p}><path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z" /><path d="M9 9h7M9 12.5h7M9 16h4" /><path d="M17 20v-3l2 1.5L21 17" /></Svg>
);
export const IconGlobe = (p: P) => (
  <Svg {...p}><circle cx="12" cy="12" r="8.5" /><path d="M3.5 12h17M12 3.5c2.5 2.3 3.8 5.2 3.8 8.5s-1.3 6.2-3.8 8.5c-2.5-2.3-3.8-5.2-3.8-8.5s1.3-6.2 3.8-8.5Z" /></Svg>
);
export const IconZip = (p: P) => (
  <Svg {...p}><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M12 3v3M12 8v1M12 11v1M12 14v1" /><path d="M10.5 18h3v-2h-3z" /></Svg>
);
export const IconPdf = (p: P) => (
  <Svg {...p}><path d="M6 3h9l4 4v14H6z" /><path d="M15 3v4h4" /><path d="M9 13h1.5a1.2 1.2 0 0 1 0 2.4H9zM9 15.4V18M13.5 18v-5h1a2.5 2.5 0 0 1 0 5z" /></Svg>
);
export const IconDocx = (p: P) => (
  <Svg {...p}><path d="M6 3h9l4 4v14H6z" /><path d="M15 3v4h4" /><path d="M9 13l1.6 5 1.4-3.6L13.4 18 15 13" /></Svg>
);
export const IconLatex = (p: P) => (
  <Svg {...p}><path d="M6 3h9l4 4v14H6z" /><path d="M15 3v4h4" /><path d="M8 17h8M9 17l1.2-3.2L12 16l1.8-2.2L15 17" /></Svg>
);
export const IconLink = (p: P) => (
  <Svg {...p}><path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1.2 1.2" /><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1.2-1.2" /></Svg>
);
export const IconSpark = (p: P) => (
  <Svg {...p}><path d="M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M18.4 5.6l-2.8 2.8M8.4 15.6l-2.8 2.8" /></Svg>
);
export const IconValidate = (p: P) => (
  <Svg {...p}><path d="M9 3h6l4 4v6a7 7 0 0 1-7 7 7 7 0 0 1-7-7V7z" /><path d="m9.5 11.5 2 2 3.5-4" /></Svg>
);
export const IconUser = (p: P) => (
  <Svg {...p}><circle cx="12" cy="8" r="4" /><path d="M4.5 20a7.5 7.5 0 0 1 15 0" /></Svg>
);
export const IconLock = (p: P) => (
  <Svg {...p}><rect x="5" y="10.5" width="14" height="9.5" rx="2" /><path d="M8 10.5V8a4 4 0 1 1 8 0v2.5" /></Svg>
);
export const IconMail = (p: P) => (
  <Svg {...p}><rect x="3" y="5" width="18" height="14" rx="2" /><path d="m3.5 6.5 8.5 6 8.5-6" /></Svg>
);
export const IconChevron = (p: P) => (
  <Svg {...p}><path d="m9 6 6 6-6 6" /></Svg>
);
