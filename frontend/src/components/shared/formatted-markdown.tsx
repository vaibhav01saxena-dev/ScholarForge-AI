"use client";

import * as React from "react";

const LATEX_SYMBOLS: Record<string, string> = {
  "\\sum": "∑",
  "\\Sigma": "Σ",
  "\\Delta": "Δ",
  "\\Omega": "Ω",
  "\\Theta": "Θ",
  "\\Lambda": "Λ",
  "\\Phi": "Φ",
  "\\Psi": "Ψ",
  "\\prod": "∏",
  "\\int": "∫",
  "\\alpha": "α",
  "\\beta": "β",
  "\\gamma": "γ",
  "\\delta": "δ",
  "\\epsilon": "ε",
  "\\theta": "θ",
  "\\lambda": "λ",
  "\\mu": "μ",
  "\\sigma": "σ",
  "\\rho": "ρ",
  "\\phi": "φ",
  "\\omega": "ω",
  "\\times": "×",
  "\\cdot": "·",
  "\\leq": "≤",
  "\\geq": "≥",
  "\\neq": "≠",
  "\\approx": "≈",
  "\\equiv": "≡",
  "\\in": "∈",
  "\\notin": "∉",
  "\\subset": "⊂",
  "\\rightarrow": "→",
  "\\to": "→",
  "\\leftarrow": "←",
  "\\infty": "∞",
  "\\pm": "±",
};

function replaceFractions(expr: string): string {
  let s = expr;
  while (s.includes("\\frac{")) {
    const idx = s.indexOf("\\frac{");
    const readGroup = (start: number): [string, number] | null => {
      if (s[start] !== "{") return null;
      let depth = 0;
      for (let i = start; i < s.length; i++) {
        if (s[i] === "{") depth++;
        else if (s[i] === "}") {
          depth--;
          if (depth === 0) return [s.slice(start + 1, i), i + 1];
        }
      }
      return null;
    };
    const num = readGroup(idx + 5);
    if (!num) break;
    const den = readGroup(num[1]);
    if (!den) break;
    s = s.slice(0, idx) + `(${num[0]}) / (${den[0]})` + s.slice(den[1]);
  }
  return s;
}

function renderMathNodes(expr: string, keyPrefix: string): React.ReactNode[] {
  let s = expr.trim();
  s = s.replace(/\\(?:text|mathrm|mathbf|operatorname)\{([^}]*)\}/g, "$1");
  s = replaceFractions(s);
  s = s.replace(/\\sqrt\{([^}]*)\}/g, "√($1)");
  for (const [cmd, sym] of Object.entries(LATEX_SYMBOLS)) {
    s = s.split(cmd).join(sym);
  }
  s = s.replace(/\\([a-zA-Z]+)/g, "$1");

  const nodes: React.ReactNode[] = [];
  const tokenRe = /(\^\{[^}]+\}|\^[A-Za-z0-9]|_\{[^}]+\}|_[A-Za-z0-9])/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let idx = 0;
  while ((m = tokenRe.exec(s)) !== null) {
    if (m.index > last) {
      nodes.push(s.slice(last, m.index).replace(/[{}]/g, ""));
    }
    const tok = m[0];
    const body = tok.slice(1).replace(/^\{|\}$/g, "");
    if (tok.startsWith("^")) {
      nodes.push(<sup key={`${keyPrefix}-sup-${idx++}`}>{body}</sup>);
    } else {
      nodes.push(<sub key={`${keyPrefix}-sub-${idx++}`}>{body}</sub>);
    }
    last = m.index + tok.length;
  }
  if (last < s.length) {
    nodes.push(s.slice(last).replace(/[{}]/g, ""));
  }
  return nodes;
}

function renderInline(text: string, keyPrefix: string): React.ReactNode[] {
  const cleaned = text.replace(
    /\b(?:schema|orm|model|endpoint):([A-Za-z_][A-Za-z0-9_]*)\b/g,
    "$1"
  );
  const tokenRe =
    /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|(?<!\$)\$(?!\$)[^$\n]+?\$(?!\$)|\\\(.+?\\\)|\[\d+(?:\s*,\s*\d+)*\])/g;
  const nodes: React.ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  let idx = 0;
  while ((m = tokenRe.exec(cleaned)) !== null) {
    if (m.index > last) {
      nodes.push(cleaned.slice(last, m.index));
    }
    const tok = m[0];
    const k = `${keyPrefix}-${idx++}`;
    if (tok.startsWith("**") && tok.endsWith("**")) {
      nodes.push(<strong key={k}>{tok.slice(2, -2)}</strong>);
    } else if (tok.startsWith("*") && tok.endsWith("*")) {
      nodes.push(<em key={k}>{tok.slice(1, -1)}</em>);
    } else if (tok.startsWith("`") && tok.endsWith("`")) {
      nodes.push(
        <code
          key={k}
          className="mono rounded bg-black/5 px-1 py-0.5 text-[0.88em]"
        >
          {tok.slice(1, -1)}
        </code>
      );
    } else if (
      (tok.startsWith("$") && tok.endsWith("$")) ||
      (tok.startsWith("\\(") && tok.endsWith("\\)"))
    ) {
      const inner = tok.startsWith("$") ? tok.slice(1, -1) : tok.slice(2, -2);
      nodes.push(
        <span key={k} className="italic">
          {renderMathNodes(inner, k)}
        </span>
      );
    } else if (tok.startsWith("[") && tok.endsWith("]")) {
      nodes.push(
        <span key={k} className="cite">
          {tok}
        </span>
      );
    } else {
      nodes.push(tok);
    }
    last = m.index + tok.length;
  }
  if (last < cleaned.length) {
    nodes.push(cleaned.slice(last));
  }
  return nodes;
}

export function FormattedMarkdown({ content }: { content: string }) {
  if (!content.trim()) {
    return (
      <p className="italic opacity-65">
        This section has no generated content yet.
      </p>
    );
  }

  // Split block math $$...$$ and \[...\] + fenced code blocks
  const blockRe =
    /(```[\s\S]*?```|\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\])/g;
  const parts = content.split(blockRe);
  const elements: React.ReactNode[] = [];

  parts.forEach((part, pIdx) => {
    if (!part.trim()) return;
    if (part.startsWith("```") && part.endsWith("```")) {
      const body = part.replace(/^```[^\n]*\n?/, "").replace(/```$/, "");
      if (body.includes("flowchart ") || body.includes("graph ")) {
        return;
      }
      elements.push(
        <pre
          key={`code-${pIdx}`}
          className="mono my-4 overflow-x-auto rounded border border-black/15 bg-black/5 p-3 text-[12px] leading-relaxed"
        >
          {body.trim()}
        </pre>
      );
      return;
    }
    if (
      (part.startsWith("$$") && part.endsWith("$$")) ||
      (part.startsWith("\\[") && part.endsWith("\\]"))
    ) {
      const inner = part.slice(2, -2);
      elements.push(
        <div
          key={`math-${pIdx}`}
          className="my-4 text-center font-serif text-[16px] italic"
        >
          {renderMathNodes(inner, `bm-${pIdx}`)}
        </div>
      );
      return;
    }

    const lines = part.split(/\r?\n/);
    let i = 0;
    while (i < lines.length) {
      const line = lines[i].trim();
      if (!line) {
        i++;
        continue;
      }

      // Headings
      const hm = line.match(/^(#{1,4})\s+(.+)$/);
      if (hm) {
        const level = hm[1].length;
        const text = hm[2];
        if (level <= 2) {
          elements.push(
            <h2 key={`h-${pIdx}-${i}`}>{renderInline(text, `h-${pIdx}-${i}`)}</h2>
          );
        } else {
          elements.push(
            <h3 key={`h-${pIdx}-${i}`}>{renderInline(text, `h-${pIdx}-${i}`)}</h3>
          );
        }
        i++;
        continue;
      }

      // Table
      if (line.startsWith("|") && line.endsWith("|") && line.split("|").length >= 4) {
        const rows: string[][] = [];
        while (i < lines.length) {
          const ts = lines[i].trim();
          if (ts.startsWith("|") && ts.endsWith("|")) {
            const cells = ts
              .slice(1, -1)
              .split("|")
              .map((c) => c.trim());
            if (!cells.every((c) => /^:?-{2,}:?$/.test(c))) {
              rows.push(cells);
            }
            i++;
          } else {
            break;
          }
        }
        if (rows.length > 0) {
          elements.push(
            <div key={`tbl-${pIdx}-${i}`} className="my-4 overflow-x-auto">
              <table className="w-full border-collapse text-[13px]">
                <thead>
                  <tr>
                    {rows[0].map((cell, cIdx) => (
                      <th
                        key={cIdx}
                        className="border border-black/20 bg-black/5 px-2.5 py-1.5 text-left font-semibold"
                      >
                        {renderInline(cell, `th-${pIdx}-${cIdx}`)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.slice(1).map((row, rIdx) => (
                    <tr key={rIdx}>
                      {row.map((cell, cIdx) => (
                        <td
                          key={cIdx}
                          className="border border-black/15 px-2.5 py-1.5"
                        >
                          {renderInline(cell, `td-${pIdx}-${rIdx}-${cIdx}`)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }
        continue;
      }

      // Bullet list
      if (/^[-*]\s+/.test(line)) {
        const items: string[] = [];
        while (i < lines.length && /^[-*]\s+/.test(lines[i].trim())) {
          items.push(lines[i].trim().replace(/^[-*]\s+/, ""));
          i++;
        }
        elements.push(
          <ul key={`ul-${pIdx}-${i}`} className="my-3 list-disc space-y-1.5 pl-6">
            {items.map((it, idx) => (
              <li key={idx}>{renderInline(it, `ul-${pIdx}-${i}-${idx}`)}</li>
            ))}
          </ul>
        );
        continue;
      }

      // Ordered list
      if (/^\d+\.\s+/.test(line)) {
        const items: string[] = [];
        while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
          items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
          i++;
        }
        elements.push(
          <ol key={`ol-${pIdx}-${i}`} className="my-3 list-decimal space-y-1.5 pl-6">
            {items.map((it, idx) => (
              <li key={idx}>{renderInline(it, `ol-${pIdx}-${i}-${idx}`)}</li>
            ))}
          </ol>
        );
        continue;
      }

      // Paragraph
      const paraLines: string[] = [line];
      i++;
      while (
        i < lines.length &&
        lines[i].trim() &&
        !/^(#{1,4}\s+|[-*]\s+|\d+\.\s+|\|)/.test(lines[i].trim())
      ) {
        paraLines.push(lines[i].trim());
        i++;
      }
      elements.push(
        <p key={`p-${pIdx}-${i}`}>
          {renderInline(paraLines.join(" "), `p-${pIdx}-${i}`)}
        </p>
      );
    }
  });

  return <div className="paper-body">{elements}</div>;
}
