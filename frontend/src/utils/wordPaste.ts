/**
 * HTML collé (Word, Google Docs, page web) → texte du format des questions :
 * **gras**, `code`, listes, tableaux GFM, blocs ``` et formules $…$ / $$…$$ (équations Word converties).
 */
import { ommlCommentToLatex } from "./ommlToLatex";

export type PasteConversion = {
  text: string;
  /** Équations Word sans OMML lisible (seule l'image de secours était présente). */
  missingEquations: number;
  /** Images du document jointes en base64 (data: URI), dans l'ordre du document. */
  images: string[];
  /** Images sans contenu récupérable (lien file:///) : à ajouter avec le bouton image. */
  droppedImages: number;
};

const MISSING_EQUATION = "[נוסחה]";
const HEBREW_RE = /[֐-׿יִ-ﭏ]/;
const MONO_RE =/courier|consolas|monaco|menlo|lucida console|monospace|source code/i;
const BLOCK_TAGS = new Set(["p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol", "table", "pre", "blockquote", "section", "article", "body", "center"]);
const SKIP_TAGS = new Set(["style", "script", "head", "title", "meta", "link", "xml", "o:p", "w:sdtpr"]);

type Block =
  | { kind: "line"; text: string }
  | { kind: "blank" }
  | { kind: "code"; text: string }
  | { kind: "item"; text: string }
  | { kind: "table"; text: string }
  | { kind: "display"; text: string };

type Walk = {
  /** Profondeur de contenu de secours à ignorer (image d'équation, puce de liste) ; Word imbrique les [if]. */
  skipDepth: number;
  /** Images du document en data: URI (Word les joint en base64), hors images de secours des équations. */
  images: string[];
  equationConverted: boolean;
  missingEquations: number;
  droppedImages: number;
  displays: string[];
};

function styleOf(el: Element): string {
  return (el.getAttribute("style") ?? "").toLowerCase();
}

/** Valeur exacte d'une propriété CSS inline (`font-weight`, pas `mso-ansi-font-weight`). */
function styleProp(el: Element, name: string): string | null {
  for (const decl of styleOf(el).split(";")) {
    const at = decl.indexOf(":");
    if (at !== -1 && decl.slice(0, at).trim() === name) return decl.slice(at + 1).trim();
  }
  return null;
}

/** Police à chasse fixe = code ; jamais pour de l'hébreu (Word garde parfois Courier sur le texte RTL). */
function isMonoEl(el: Element): boolean {
  if (HEBREW_RE.test(el.textContent ?? "")) return false;
  const tag = el.tagName.toLowerCase();
  if (tag === "code" || tag === "pre" || tag === "kbd" || tag === "tt") return true;
  return MONO_RE.test(el.getAttribute("face") ?? "") || MONO_RE.test(styleProp(el, "font-family") ?? "");
}

function isBoldEl(el: Element): boolean {
  const tag = el.tagName.toLowerCase();
  const weight = styleProp(el, "font-weight");
  if (weight) return weight === "bold" || weight === "bolder" || Number(weight) >= 600;
  return tag === "b" || tag === "strong";
}

/** `\`, `$` et `_` toujours ; `*` seulement s'il pourrait former un *italique* (2+ dans le texte). */
function escapeText(text: string): string {
  const escaped = text.replace(/([\\$_])/g, "\\$1");
  return (escaped.match(/\*/g) ?? []).length >= 2 ? escaped.replace(/\*/g, "\\*") : escaped;
}

/** Commentaires conditionnels de Word : équation OMML, image de secours, puce de liste. */
function handleComment(data: string, st: Walk): string {
  const d = data.trim();
  if (/^\[if gte msEquation/i.test(d)) {
    const eq = ommlCommentToLatex(d);
    st.equationConverted = !!eq;
    if (!eq) return "";
    if (eq.display) {
      st.displays.push(eq.latex);
      return `\u0004${st.displays.length - 1}\u0004`;
    }
    return `$${eq.latex.replace(/\n/g, " ")}$`;
  }
  if (st.skipDepth > 0) {
    if (/^\[if [^\]]*\]$/i.test(d)) st.skipDepth += 1;
    else if (/^\[endif\]$/i.test(d)) st.skipDepth -= 1;
    return "";
  }
  if (/^\[if !msEquation\]$/i.test(d)) {
    st.skipDepth = 1;
    if (st.equationConverted) {
      st.equationConverted = false;
      return "";
    }
    st.missingEquations += 1;
    return MISSING_EQUATION;
  }
  if (/^\[if !(supportLists|supportLineBreakNewLine|supportFields)\]$/i.test(d)) st.skipDepth = 1;
  return "";
}

function wrapInline(inner: string, mark: string): string {
  const m = inner.match(/^(\s*)([\s\S]*?)(\s*)$/)!;
  return m[2] ? `${m[1]}${mark}${m[2]}${mark}${m[3]}` : inner;
}

function inline(node: Node, st: Walk, mono: boolean, bold: boolean): string {
  if (node.nodeType === Node.COMMENT_NODE) return handleComment((node as Comment).data, st);
  if (node.nodeType === Node.TEXT_NODE) {
    if (st.skipDepth > 0) return "";
    const raw = (node.textContent ?? "").replace(/[ \t\r\n]+/g, " ").replace(/ /g, " ");
    return mono ? raw : escapeText(raw);
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return "";
  const el = node as Element;
  const tag = el.tagName.toLowerCase();
  if (SKIP_TAGS.has(tag)) return "";
  if (/mso-list:\s*ignore/.test(styleOf(el))) return "";
  if (tag === "br") return st.skipDepth > 0 ? "" : "\n";
  if (tag === "img") {
    if (st.skipDepth > 0) return "";
    const src = el.getAttribute("src") ?? "";
    if (/^data:image\//i.test(src)) st.images.push(src.replace(/\s+/g, ""));
    else st.droppedImages += 1;
    return "";
  }
  const nextMono = mono || isMonoEl(el);
  const nextBold = !nextMono && (bold || isBoldEl(el));
  const inner = Array.from(el.childNodes).map((n) => inline(n, st, nextMono, nextBold)).join("");
  if (nextMono && !mono) return wrapInline(inner, "`");
  if (nextBold && !bold) return wrapInline(inner, "**");
  return inner;
}

/** Tout le texte visible du paragraphe est-il en police à chasse fixe (ligne de code) ? */
function paragraphIsMono(p: Element): boolean {
  if (isMonoEl(p)) return true;
  const walker = p.ownerDocument.createTreeWalker(p, NodeFilter.SHOW_TEXT);
  let seen = false;
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (!(n.textContent ?? "").replace(/ /g, " ").trim()) continue;
    seen = true;
    let el = n.parentElement;
    let mono = false;
    while (el && el !== p.parentElement) {
      if (isMonoEl(el)) {
        mono = true;
        break;
      }
      el = el.parentElement;
    }
    if (!mono) return false;
  }
  return seen;
}

function cleanInline(text: string): string {
  return text
    .replace(/\*\*\*\*/g, "")
    .replace(/(?<!`)``(?!`)/g, "")
    .replace(/[ ]{2,}/g, " ")
    .trim();
}

/** Marqueur Word d'un élément de liste (« · », « 1. », « א. »). */
function listMarker(p: Element): string {
  const ignore = Array.from(p.querySelectorAll("span")).find((s) => /mso-list:\s*ignore/.test(styleOf(s)));
  const marker = (ignore?.textContent ?? "").replace(/ /g, " ").trim();
  if (/^\d+[.)]$/.test(marker)) return `${marker.replace(")", ".")} `;
  if (/[\p{L}\p{N}]/u.test(marker)) return `${marker} `;
  return "- ";
}

function listLevel(p: Element): number {
  return Number(styleOf(p).match(/level(\d+)/)?.[1] ?? "1");
}

function resolveDisplays(text: string, st: Walk): string {
  return text.replace(/\u0004(\d+)\u0004/g, (_, i) => `$$${st.displays[Number(i)].replace(/\n/g, " ")}$$`);
}

function pushParagraph(text: string, blocks: Block[], st: Walk) {
  const content = cleanInline(text);
  const only = content.match(/^\u0004(\d+)\u0004$/);
  if (only) {
    blocks.push({ kind: "display", text: st.displays[Number(only[1])] });
    return;
  }
  const withDisplays = resolveDisplays(content, st);
  if (!withDisplays) {
    blocks.push({ kind: "blank" });
    return;
  }
  for (const line of withDisplays.split("\n")) blocks.push(line.trim() ? { kind: "line", text: line.trim() } : { kind: "blank" });
}

function tableBlock(table: Element, st: Walk): string {
  const rows = Array.from(table.querySelectorAll("tr")).filter((tr) => tr.closest("table") === table);
  const cells = rows.map((tr) =>
    Array.from(tr.children)
      .filter((c) => /^(td|th)$/i.test(c.tagName))
      .map((c) => {
        const sub: Block[] = [];
        walkBlocks(c, sub, st, 0);
        return sub
          .map((b) => ("text" in b ? b.text : ""))
          .filter(Boolean)
          .join(" ")
          .replace(/(?<!\\)\|/g, "\\|")
          .replace(/\$\$/g, "$");
      }),
  ).filter((r) => r.some((c) => c.trim()));
  if (cells.length === 0) return "";
  const cols = Math.max(...cells.map((r) => r.length));
  const line = (r: string[]) => `| ${Array.from({ length: cols }, (_, i) => r[i] ?? "").join(" | ")} |`;
  return [line(cells[0]), `|${Array.from({ length: cols }, () => "---").join("|")}|`, ...cells.slice(1).map(line)].join("\n");
}

function walkBlocks(parent: Element, blocks: Block[], st: Walk, depth: number) {
  let pending = "";
  const flush = () => {
    if (pending.trim()) pushParagraph(pending, blocks, st);
    pending = "";
  };
  for (const node of Array.from(parent.childNodes)) {
    if (node.nodeType !== Node.ELEMENT_NODE) {
      pending += inline(node, st, false, false);
      continue;
    }
    const el = node as Element;
    const tag = el.tagName.toLowerCase();
    if (SKIP_TAGS.has(tag)) continue;
    if (!BLOCK_TAGS.has(tag) && !(tag === "div" || el.querySelector("p,div,table,ul,ol,li,h1,h2,h3,h4,pre"))) {
      pending += inline(el, st, false, false);
      continue;
    }
    flush();
    if (tag === "table") {
      const text = tableBlock(el, st);
      if (text) blocks.push({ kind: "table", text });
    } else if (tag === "ul" || tag === "ol") {
      let n = 1;
      for (const li of Array.from(el.children).filter((c) => c.tagName.toLowerCase() === "li")) {
        const own = Array.from(li.childNodes).filter((c) => !(c.nodeType === 1 && /^(ul|ol)$/i.test((c as Element).tagName)));
        const text = resolveDisplays(cleanInline(own.map((c) => inline(c, st, false, false)).join("")), st);
        blocks.push({ kind: "item", text: `${"   ".repeat(depth)}${tag === "ol" ? `${n++}.` : "-"} ${text}` });
        for (const sub of Array.from(li.children).filter((c) => /^(ul|ol)$/i.test(c.tagName))) {
          walkBlocks(sub.parentElement === li ? wrapSingle(sub) : sub, blocks, st, depth + 1);
        }
      }
    } else if (tag === "pre") {
      for (const line of (el.textContent ?? "").replace(/ /g, " ").split("\n")) blocks.push({ kind: "code", text: line });
    } else if (/^h[1-6]$/.test(tag)) {
      const text = resolveDisplays(cleanInline(inline(el, st, false, true)), st);
      if (text) blocks.push({ kind: "line", text: `**${text}**` });
    } else if (/mso-list:/.test(styleOf(el)) && !/mso-list:\s*none/.test(styleOf(el))) {
      const text = resolveDisplays(cleanInline(inline(el, st, false, false)), st);
      blocks.push({ kind: "item", text: `${"   ".repeat(listLevel(el) - 1)}${listMarker(el)}${text}` });
    } else if ((tag === "p" || tag === "div") && !el.querySelector("p,div,table,ul,ol") && paragraphIsMono(el)) {
      const text = inline(el, st, true, false).replace(/\n$/, "");
      for (const line of text.split("\n")) blocks.push({ kind: "code", text: line.replace(/\s+$/, "") });
    } else if ((tag === "p" || tag === "li" || tag === "center") && !el.querySelector("p,div,table,ul,ol")) {
      pushParagraph(inline(el, st, false, false), blocks, st);
    } else {
      walkBlocks(el, blocks, st, depth);
    }
  }
  flush();
}

/** Liste imbriquée directement dans un <li> : on la traite comme un conteneur d'une seule liste. */
function wrapSingle(list: Element): Element {
  const wrapper = list.ownerDocument.createElement("div");
  wrapper.appendChild(list.cloneNode(true));
  return wrapper;
}

function assemble(blocks: Block[]): string {
  const out: string[] = [];
  const blankLine = () => {
    if (out.length && out[out.length - 1] !== "") out.push("");
  };
  for (let i = 0; i < blocks.length; i += 1) {
    const b = blocks[i];
    if (b.kind === "blank") {
      blankLine();
    } else if (b.kind === "code") {
      const lines: string[] = [];
      while (i < blocks.length && blocks[i].kind === "code") lines.push((blocks[i++] as { text: string }).text);
      i -= 1;
      while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
      if (lines.length) {
        blankLine();
        out.push("```", ...lines, "```", "");
      }
    } else if (b.kind === "item") {
      out.push(b.text);
      // Sans ligne vide, le paragraphe suivant serait rattaché au dernier élément de la liste.
      if (blocks[i + 1] && blocks[i + 1].kind !== "item") out.push("");
    } else if (b.kind === "table") {
      blankLine();
      out.push(b.text, "");
    } else if (b.kind === "display") {
      blankLine();
      out.push("$$", b.text, "$$", "");
    } else {
      out.push(b.text);
    }
  }
  return out.join("\n").replace(/\n{3,}/g, "\n\n").trim();
}

/** Image base64 du presse-papiers → fichier à téléverser ; null si le data: URI est illisible. */
export function dataUriToFile(uri: string, name = "pasted-image"): File | null {
  const m = uri.match(/^data:(image\/[a-z0-9.+-]+);base64,(.+)$/i);
  if (!m) return null;
  try {
    const bin = atob(m[2]);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
    const ext = m[1].split("/")[1].replace("jpeg", "jpg").replace(/\+.*/, "");
    return new File([bytes], `${name}.${ext}`, { type: m[1] });
  } catch {
    return null;
  }
}

/** Le HTML vaut-il une conversion (sinon on laisse le collage texte natif) ? */
export function shouldConvertPastedHtml(html: string): boolean {
  return /<(b|strong|table|ul|ol|li|h[1-6]|pre|code)\b|mso-|msEquation|font-weight|font-family|urn:schemas-microsoft-com/i.test(html);
}

export function convertPastedHtml(html: string): PasteConversion {
  const doc = new DOMParser().parseFromString(html, "text/html");
  const st: Walk = { skipDepth: 0, images: [], equationConverted: false, missingEquations: 0, droppedImages: 0, displays: [] };
  const blocks: Block[] = [];
  walkBlocks(doc.body, blocks, st, 0);
  return { text: assemble(blocks), images: st.images, missingEquations: st.missingEquations, droppedImages: st.droppedImages };
}
