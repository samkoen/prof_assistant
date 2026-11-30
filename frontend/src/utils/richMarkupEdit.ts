/** Éditions de la barre d'outils (gras, liste, formule, tableau) : fonctions pures sur le texte + sélection. */

export type EditResult = { text: string; selectionStart: number; selectionEnd: number };

const BIDI_MARK_RE = /[‎‏]/g;

function lineStartAt(value: string, pos: number): number {
  return value.lastIndexOf("\n", pos - 1) + 1;
}

/** Entoure la sélection (ou un texte d'exemple sélectionné) : **gras**, `code`, $formule$. */
export function wrapSelection(
  value: string,
  start: number,
  end: number,
  before: string,
  after: string,
  placeholder: string,
): EditResult {
  const selected = value.slice(start, end);
  if (selected && value.slice(start - before.length, start) === before && value.slice(end, end + after.length) === after) {
    const text = value.slice(0, start - before.length) + selected + value.slice(end + after.length);
    return { text, selectionStart: start - before.length, selectionEnd: end - before.length };
  }
  const inner = selected || placeholder;
  const text = value.slice(0, start) + before + inner + after + value.slice(end);
  const selectionStart = start + before.length;
  return { text, selectionStart, selectionEnd: selectionStart + inner.length };
}

/** Préfixe chaque ligne de la sélection (« - », « 1. ») ; un second clic retire le préfixe. */
export function prefixLines(value: string, start: number, end: number, ordered: boolean): EditResult {
  const from = lineStartAt(value, start);
  const nextBreak = value.indexOf("\n", Math.max(end - (end > start ? 1 : 0), start));
  const to = nextBreak === -1 ? value.length : nextBreak;
  const lines = value.slice(from, to).split("\n");
  const markerRe = ordered ? /^([‎‏]*)\d+\.\s/ : /^([‎‏]*)[-*]\s/;
  const allMarked = lines.every((l) => markerRe.test(l));
  const next = lines.map((line, i) => {
    if (allMarked) return line.replace(markerRe, "$1");
    const mark = line.match(/^[‎‏]*/)?.[0] ?? "";
    return `${mark}${ordered ? `${i + 1}.` : "-"} ${line.slice(mark.length)}`;
  });
  const block = next.join("\n");
  const text = value.slice(0, from) + block + value.slice(to);
  return { text, selectionStart: from, selectionEnd: from + block.length };
}

/**
 * Le curseur est-il dans une formule déjà ouverte : `$…$` de la ligne, ou bloc `$$…$$` (même sur plusieurs lignes) ?
 * On suit l'état depuis le début du texte : `$$` ouvre/ferme un bloc, `$` hors bloc une formule en ligne
 * (fermée par un saut de ligne) ; `\$` et `\\` sont des échappements.
 */
export function cursorInsideMath(value: string, pos: number): boolean {
  let display = false;
  let inline = false;
  for (let i = 0; i < pos; i += 1) {
    const ch = value[i];
    if (ch === "\\") {
      i += 1;
    } else if (ch === "\n") {
      inline = false;
    } else if (ch === "$") {
      if (!inline && value[i + 1] === "$" && i + 1 < pos) {
        display = !display;
        i += 1;
      } else if (!display) {
        inline = !inline;
      }
    }
  }
  return display || inline;
}

/**
 * Insère un morceau de LaTeX. Hors formule, il est entouré de `$…$`.
 * `snippet` peut contenir `|` : l'emplacement sélectionné après insertion (ex. `\frac{|a|}{b}`).
 */
export function insertLatex(value: string, start: number, end: number, snippet: string): EditResult {
  const inside = cursorInsideMath(value, start);
  const selected = value.slice(start, end);
  const [pre, mid = "", post = ""] = snippet.split("|");
  const body = selected ? `${pre}${selected}${post}` : `${pre}${mid}${post}`;
  const open = inside ? "" : "$";
  const inserted = `${open}${body}${open}`;
  const text = value.slice(0, start) + inserted + value.slice(end);
  const selStart = start + open.length + pre.length;
  const selLen = selected ? selected.length : mid.length;
  return { text, selectionStart: selStart, selectionEnd: selStart + selLen };
}

/** Bloc sur ses propres lignes (tableau, formule centrée), séparé du texte par une ligne vide. */
export function insertBlock(value: string, start: number, end: number, block: string, selectInBlock?: string): EditResult {
  const head = value.slice(0, start).replace(BIDI_MARK_RE, "");
  const tail = value.slice(end).replace(BIDI_MARK_RE, "");
  const lead = !head.trim() ? "" : head.endsWith("\n\n") ? "" : head.endsWith("\n") ? "\n" : "\n\n";
  const trail = !tail.trim() ? "" : tail.startsWith("\n\n") ? "" : tail.startsWith("\n") ? "\n" : "\n\n";
  const inserted = `${lead}${block}${trail}`;
  const text = value.slice(0, start) + inserted + value.slice(end);
  const at = selectInBlock ? block.indexOf(selectInBlock) : -1;
  if (at === -1) {
    const caret = start + lead.length + block.length;
    return { text, selectionStart: caret, selectionEnd: caret };
  }
  const selStart = start + lead.length + at;
  return { text, selectionStart: selStart, selectionEnd: selStart + selectInBlock!.length };
}

export function tableTemplate(cols: number, rows: number, headerLabel: (i: number) => string): string {
  const header = `| ${Array.from({ length: cols }, (_, i) => headerLabel(i + 1)).join(" | ")} |`;
  const sep = `|${Array.from({ length: cols }, () => "---").join("|")}|`;
  const row = `|${Array.from({ length: cols }, () => "   ").join("|")}|`;
  return [header, sep, ...Array.from({ length: rows }, () => row)].join("\n");
}

/** Insère du texte collé à la place de la sélection, curseur à la fin. */
export function replaceSelection(value: string, start: number, end: number, inserted: string): EditResult {
  const text = value.slice(0, start) + inserted + value.slice(end);
  const caret = start + inserted.length;
  return { text, selectionStart: caret, selectionEnd: caret };
}
