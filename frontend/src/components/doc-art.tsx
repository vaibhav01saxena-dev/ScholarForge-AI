'use client';

/**
 * Document cover previews — original, generated visual assets (pure CSS/SVG,
 * no image files). Variants give each document kind a distinct, meaningful cover.
 */

import React from 'react';

export function DocCover({
  title,
  kind,
  completion,
  size = 'md',
}: {
  title: string;
  kind: string;
  completion: number;
  size?: 'sm' | 'md' | 'lg';
}) {
  const h = size === 'sm' ? 120 : size === 'lg' ? 260 : 168;
  return (
    <div
      className="paper relative overflow-hidden select-none"
      style={{ height: h, borderRadius: size === 'sm' ? 4 : 6 }}
      aria-hidden="true"
    >
      <div className="absolute inset-0 flex flex-col" style={{ padding: size === 'sm' ? 12 : 18 }}>
        <div className="flex items-center justify-between">
          <span
            className="mono uppercase"
            style={{ fontSize: size === 'sm' ? 5.5 : 7, letterSpacing: '0.18em', color: 'var(--paper-ink-dim)' }}
          >
            ScholarForge · {kind}
          </span>
          <span style={{ fontFamily: 'var(--font-serif)', fontStyle: 'italic', fontSize: size === 'sm' ? 9 : 12, color: 'var(--accent)' }}>
            S
          </span>
        </div>
        <div
          style={{
            fontFamily: 'var(--font-serif)',
            fontWeight: 500,
            fontSize: size === 'lg' ? 24 : size === 'sm' ? 10 : 15,
            lineHeight: 1.12,
            marginTop: size === 'sm' ? 6 : 12,
            color: 'var(--paper-ink)',
          }}
        >
          {title}
        </div>
        <div className="mt-2 space-y-1.5 flex-1">
          {[95, 85, 70, 90].map((w, i) => (
            <div
              key={i}
              style={{
                width: `${w}%`,
                height: size === 'sm' ? 2.5 : 4,
                borderRadius: 2,
                background: 'var(--paper-ink)',
                opacity: 0.16,
              }}
            />
          ))}
        </div>
        <div style={{ height: size === 'sm' ? 16 : 26, background: 'var(--accent)', opacity: 0.32, borderLeft: '2px solid var(--accent)', marginBottom: 8 }} />
        <div className="flex items-center gap-2">
          <div style={{ flex: 1, height: 2, background: 'var(--paper-ink)', opacity: 0.14, borderRadius: 2 }}>
            <div style={{ width: `${completion}%`, height: '100%', background: 'var(--accent)', borderRadius: 2 }} />
          </div>
          <span className="mono" style={{ fontSize: size === 'sm' ? 5.5 : 7, letterSpacing: '0.1em', color: 'var(--paper-ink-dim)' }}>
            {completion}%
          </span>
        </div>
      </div>
    </div>
  );
}

/** Abstract architecture-diagram illustration used for screenshot covers. */
export function DiagramArt({ seed = 0, height = 120 }: { seed?: number; height?: number }) {
  const nodes = [
    { x: 40, y: 60 }, { x: 120, y: 30 }, { x: 120, y: 90 }, { x: 205, y: 60 }, { x: 280, y: 35 }, { x: 280, y: 92 },
  ];
  const shifted = nodes.map((n, i) => ({ ...n, x: n.x + ((seed * 13 + i * 7) % 14) - 7, y: n.y + ((seed * 9 + i * 11) % 18) - 9 }));
  return (
    <svg viewBox="0 0 330 130" style={{ width: '100%', height }} aria-hidden="true">
      {shifted.slice(0, -1).map((n, i) => (
        <path key={i} d={`M${n.x} ${n.y} L${shifted[i + 1].x} ${shifted[i + 1].y}`} stroke="var(--line-strong)" />
      ))}
      {shifted.map((n, i) => (
        <g key={i}>
          <circle cx={n.x} cy={n.y} r={i === 0 ? 7 : 5} fill={i === 0 ? 'var(--accent)' : 'var(--surface-3)'} stroke="var(--line-strong)" />
          <circle cx={n.x} cy={n.y} r={i === 0 ? 3 : 1.8} fill={i === 0 ? 'var(--accent-strong)' : 'var(--accent)'} opacity={0.8} />
        </g>
      ))}
      <rect x={16} y={14} width={52} height={11} rx={2} fill="var(--surface-3)" stroke="var(--line)" />
      <rect x={20} y={18} width={30} height={2} rx={1} fill="var(--accent)" opacity={0.7} />
    </svg>
  );
}

/** Screenshot tile: captures and figures get framed art; diagrams get the graph. */
export function ScreenshotArt({ kind, seed }: { kind: string; seed: number }) {
  if (kind === 'diagram' || kind === 'figure') {
    return (
      <div className="paper p-3" aria-hidden="true">
        <DiagramArt seed={seed} height={104} />
        <div className="flex items-center justify-between mt-1">
          <div style={{ width: '42%', height: 3, background: 'var(--paper-ink)', opacity: 0.16, borderRadius: 2 }} />
          <span className="mono" style={{ fontSize: 6, letterSpacing: '0.14em', color: 'var(--paper-ink-dim)' }}>FIG. {seed + 1}</span>
        </div>
      </div>
    );
  }
  return (
    <div className="paper relative overflow-hidden" style={{ height: 148 }} aria-hidden="true">
      <div style={{ height: 20, background: 'var(--paper-2)', borderBottom: '1px solid var(--line)' }} className="flex items-center gap-1.5 px-2">
        {[0, 1, 2].map((i) => (
          <span key={i} style={{ width: 5, height: 5, borderRadius: 99, background: 'var(--paper-ink)', opacity: 0.2 }} />
        ))}
        <div style={{ marginLeft: 6, flex: 1, height: 6, borderRadius: 3, background: 'var(--paper-ink)', opacity: 0.1 }} />
      </div>
      <div className="p-3">
        <div style={{ width: '55%', height: 6, background: 'var(--paper-ink)', opacity: 0.5, borderRadius: 2 }} />
        <div className="mt-2 space-y-1.5">
          {[90, 70, 82, 60, 88].map((w, i) => (
            <div key={i} style={{ width: `${w}%`, height: 3.5, background: 'var(--paper-ink)', opacity: 0.14, borderRadius: 2 }} />
          ))}
        </div>
        <div className="mt-2 flex gap-2">
          <div style={{ flex: 1, height: 30, background: 'var(--accent)', opacity: 0.3, borderRadius: 3 }} />
          <div style={{ flex: 1, height: 30, background: 'var(--accent-2)', opacity: 0.25, borderRadius: 3 }} />
        </div>
      </div>
    </div>
  );
}
