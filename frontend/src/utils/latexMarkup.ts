import katex from "katex";

/** Formules LaTeX : `$…$` dans une ligne, `$$…$$` en bloc (règle pandoc : pas d'espace collé aux `$`). */
const MATH_RE = /\$\$([\s\S]+?)\$\$|(?<![\\$])\$(?=[^\s$])([^$\n]*?[^\s$\\])\$(?![\d$])/g;
const MULTILINE_DISPLAY_RE = /\$\$[^$]*\n[^$]*\$\$/;
const TABLE_RE = /^[ \t‎‏]*\|?[^\n]*\|[^\n]*\n[ \t‎‏]*\|?[ \t]*:?-{3,}:?[ \t]*(\|[ \t]*:?-{3,}:?[ \t]*)*\|?[ \t]*$/m;

export type LatexSegment =
  | { kind: "text"; text: string }
  | { kind: "math"; tex: string; display: boolean };

export function hasLatexMath(text: string): boolean {
  MATH_RE.lastIndex = 0;
  return MATH_RE.test(text);
}

/** Bloc `$$ … $$` sur plusieurs lignes (ex. \begin{cases}) : demande le rendu markdown complet. */
export function hasMultilineDisplayMath(text: string): boolean {
  return MULTILINE_DISPLAY_RE.test(text);
}

export function hasMarkdownTable(text: string): boolean {
  return TABLE_RE.test(text);
}

/** Rendu markdown complet nécessaire : gras, listes, `code`, tableau ou formule centrée sur plusieurs lignes. */
export function needsMarkdownRender(text: string): boolean {
  return (
    /(\*\*.+?\*\*|__.+?__|(^|\n)[-*]\s|(^|\n)\d+\.\s|`[^`\n]+`)/m.test(text) ||
    hasMarkdownTable(text) ||
    hasMultilineDisplayMath(text)
  );
}

/** Le texte contient-il une mise en forme (aperçu en direct utile) ? */
export function usesRichMarkup(text: string): boolean {
  return needsMarkdownRender(text) || hasLatexMath(text);
}

export function splitLatexSegments(text: string): LatexSegment[] {
  const out: LatexSegment[] = [];
  let pos = 0;
  MATH_RE.lastIndex = 0;
  for (let m = MATH_RE.exec(text); m; m = MATH_RE.exec(text)) {
    if (m.index > pos) out.push({ kind: "text", text: text.slice(pos, m.index) });
    const display = m[1] !== undefined;
    out.push({ kind: "math", tex: (display ? m[1] : m[2]).trim(), display });
    pos = m.index + m[0].length;
  }
  if (pos < text.length) out.push({ kind: "text", text: text.slice(pos) });
  return out;
}

/** HTML KaTeX ; une formule invalide s'affiche en rouge au lieu de casser la page. */
export function latexToHtml(tex: string, display: boolean): string {
  return katex.renderToString(tex, { displayMode: display, throwOnError: false, strict: "ignore" });
}

/** Les formules restent LTR, même dans une phrase en hébreu. */
export const katexBidiSx = {
  "& .katex": { direction: "ltr", unicodeBidi: "isolate", fontSize: "1.1em" },
  "& .katex-display": { direction: "ltr", my: 1, overflowX: "auto", overflowY: "hidden" },
} as const;
