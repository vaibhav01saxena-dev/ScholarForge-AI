# ScholarForge — Design System & Component Organization

One application, two coordinated appearances:

- **Midnight Atelier (dark, default)** — ink-plum and obsidian surfaces, brass accents, warm ivory manuscript sheets, Fraunces display serif.
- **Editorial Desk (light)** — archival paper, subtle grid texture, cobalt ink as the main accent, restrained orange emphasis, Archivo Black editorial display type.

Both appearances share **identical navigation, layout structure, functionality, component hierarchy and document workflows**. Only the token values change. The switch lives exclusively in **Settings → Appearance**.

---

## 1. Design tokens

All colors, typography and surfaces are CSS custom properties in `app/globals.css` — the single source of truth. `:root` (and `:root[data-theme='midnight']`) defines the dark appearance; `:root[data-theme='light']` overrides every token.

| Token group | Tokens | Notes |
| --- | --- | --- |
| Surfaces | `--bg`, `--bg-2`, `--surface`, `--surface-2`, `--surface-3` | Layered, not flat: three surface steps plus page backgrounds. |
| Lines | `--line`, `--line-strong` | Hairlines and emphasis borders. |
| Text | `--text`, `--text-dim`, `--text-faint` | Three-step hierarchy; WCAG-readable on both appearances. |
| Accents | `--accent`, `--accent-strong`, `--accent-soft`, `--accent-2`, `--accent-2-soft` | Brass / cobalt primary; lilac / orange secondary. `--accent-strong` is the readable-on-accent text color. |
| Feedback | `--success`, `--warn` | Validation findings, statuses. |
| Manuscript | `--paper`, `--paper-2`, `--paper-ink`, `--paper-ink-dim` | The document sheet stays warm ivory in **both** themes — it is content, not chrome. |
| Type | `--font-serif` (Fraunces), `--font-sans` (Inter), `--font-mono` (IBM Plex Mono), `--font-body-serif` (Source Serif 4), `--font-editorial` (Archivo Black), `--font-grotesk` (Space Grotesk) | Dark uses Fraunces for display; light swaps to Archivo Black via `--font-display`. Body text and UI never change family across themes. |
| Display behavior | `--display-weight`, `--display-transform`, `--display-tracking` | Lets `.display` render italic serif in dark, uppercase grotesk-black in light from one class. |
| Depth | `--shadow-1`, `--shadow-2` | Dark: soft light-based shadows. Light: offset "print" shadows. |

**Rules**

1. No component hard-codes a color. Everything resolves through tokens.
2. The theme can only be changed via `useApp().setTheme()` from the Settings screen. `AppProvider` persists the choice (`localStorage['sf-theme']`) and sets `document.documentElement.dataset.theme`.
3. Manuscript paper tokens are theme-independent so exported content and on-screen reading feel identical.

---

## 2. Component organization

```
app/                     Next.js App Router — one route per screen
  layout.tsx             Root layout: mounts AppProvider, sets default theme
  page.tsx               Dashboard
  reports/               Project Report workspace
  papers/                Research Paper workspace
  studio/                Document Writing Studio (signature screen)
  documents/             My Documents
  references/            Reference Library
  screenshots/           Screenshot Library
  export/                Export & Validation
  settings/              Settings (appearance switch lives here only)
  login/                 Login / Registration (standalone, no shell)
  globals.css            Design tokens + primitives (see below)

components/
  app-shell.tsx          Slim top bar + drawer mount; screen title crumbs
  nav-drawer.tsx         Auto-hide overlay navigation drawer
  ui.tsx                 Dialog, Tabs, SectionHead, Kicker, Progress, Field
  doc-art.tsx            DocCover (document covers), DiagramArt, ScreenshotArt
  export-dialog.tsx      Shared export dialog (Studio + Export screen)

lib/
  app-context.tsx        Theme + toast provider (theme switch is exclusive to Settings)
  icons.tsx              Lightweight original SVG icon set (24px stroke grid)
  demo-data.ts           ALL demonstration content, fully isolated

public/fonts/            Local woff2 fonts + fonts.css (no runtime CDN dependency)
```

### Primitives in `globals.css`

`.card`, `.card-lift`, `.kicker`, `.display`, `.serif`, `.mono`, `.btn` (+ `-primary` `-outline` `-ghost` `-sm` `-icon`), `.chip` (+ variants), `.input`, `.textarea`, `.progress`, `.paper`, `.paper-body`, `.cite`, `.suggest`, `.overlay`, `.sheet`, `.toast`, `.reveal`.

These are the reusable building blocks; screens compose them with Tailwind utilities for layout and spacing. Decorative application styling never mixes into export rendering — templates (IEEE, ACM, APA, Springer, university) are applied by the backend renderer at export time.

### Navigation drawer behavior

- Collapsed by default; a subtle trigger sits at the upper-left corner.
- Desktop: hover opens, cursor-leave closes (140 ms grace), click toggles, pin control keeps it open.
- Keyboard: trigger is focusable (`Enter`/`Space` toggles), `Escape` closes, items are links with `aria-current`.
- Mobile: scrim + full drawer, tap to dismiss.
- The drawer **overlays** the workspace (`position: fixed` + `width` transition on an overlay panel) — opening it never resizes the writing studio.

### Document Writing Studio specifics

- Chapter outline and evidence inspector collapse independently (`outlineOpen`, `inspectorOpen`).
- Write mode is a `contentEditable` manuscript sheet; Preview renders the same content as a formatted article with figures and captions.
- Selection refinement: selecting text in write mode opens a floating refinement menu (Tighten / More formal / Expand); applying replaces the selection and triggers autosave. These are prototype interactions with clearly isolated demo content.
- Section regeneration proposes a replacement paragraph from approved sources only (`REGEN_PROPOSAL` in the page module, wired to demo data).
- Autosave indicator cycles `saving → saved` on edit; version history dropdown restores snapshots (demo).
- Export button opens the shared `ExportDialog` (template × format × evidence options).

---

## 3. Demonstration data policy

`lib/demo-data.ts` is the **only** place prototype content lives (user, documents, chapters, references, excerpts, screenshots, discovery results, validation findings, versions, templates). Every component receives data via props or named imports from that module, so backend integration (the real ScholarForge API through Antigravity) replaces the module without UI changes. Buttons that will call real services show a toast stating what the backend will handle — no fabricated results are rendered as real.

Removed by design: concept selector/toolbar, peer collaboration & comments, focus session tracking, global conversational copilot, fake analytics, notification buttons, unimplemented sharing.

---

## 4. Accessibility & responsiveness

- Keyboard: full drawer, dialogs (`Escape` closes, backdrop click), focus-visible outlines using the accent token.
- ARIA: `aria-current` on nav, `aria-pressed`/`aria-expanded` on toggles, `role="dialog"`, `role="tablist"`, `role="progressbar"`, `aria-hidden` on decorative art.
- Contrast: text tokens verified against both surface ramps; manuscript ink on ivory paper.
- Responsive: 12-column grids collapse (`lg:` → stacked), outline/inspector auto-hide below `lg`/`md`, drawer becomes an overlay drawer, paper padding uses `clamp()`.
- Motion: restrained reveal/scale/width transitions, all disabled under `prefers-reduced-motion`.

---

## 5. Running

```bash
npm install
npm run dev      # http://localhost:3000
npm run build && npm start
```
