/** Équations Word (OMML, telles que Word les met dans le presse-papiers HTML) → LaTeX pour KaTeX. */

const HEBREW_RE = /[֐-׿יִ-ﭏ]/;

const SYMBOLS: Record<string, string> = {
  "≥": "\\ge ", "≤": "\\le ", "≠": "\\ne ", "·": "\\cdot ", "⋅": "\\cdot ", "∙": "\\cdot ",
  "×": "\\times ", "÷": "\\div ", "±": "\\pm ", "∓": "\\mp ", "∞": "\\infty ", "→": "\\to ",
  "←": "\\leftarrow ", "⇒": "\\Rightarrow ", "⇔": "\\Leftrightarrow ", "∈": "\\in ", "∉": "\\notin ",
  "⊂": "\\subset ", "⊆": "\\subseteq ", "∪": "\\cup ", "∩": "\\cap ", "∅": "\\emptyset ",
  "∀": "\\forall ", "∃": "\\exists ", "¬": "\\neg ", "∧": "\\land ", "∨": "\\lor ", "≈": "\\approx ",
  "≡": "\\equiv ", "∝": "\\propto ", "…": "\\ldots ", "⋯": "\\cdots ", "−": "-", "′": "'",
  "α": "\\alpha ", "β": "\\beta ", "γ": "\\gamma ", "δ": "\\delta ", "ε": "\\varepsilon ", "θ": "\\theta ",
  "λ": "\\lambda ", "μ": "\\mu ", "π": "\\pi ", "ρ": "\\rho ", "σ": "\\sigma ", "τ": "\\tau ",
  "φ": "\\varphi ", "ω": "\\omega ", "Δ": "\\Delta ", "Σ": "\\Sigma ", "Ω": "\\Omega ", "Π": "\\Pi ",
  "Θ": "\\Theta ", "Λ": "\\Lambda ", "Φ": "\\Phi ",
  "{": "\\{", "}": "\\}", "%": "\\%", "#": "\\#", "_": "\\_", "^": "\\^{}", "\\": "\\backslash ",
};

const NARY: Record<string, string> = { "∑": "\\sum", "∏": "\\prod", "∫": "\\int", "∬": "\\iint", "∮": "\\oint", "⋃": "\\bigcup", "⋂": "\\bigcap" };
const ACCENTS: Record<string, string> = { "̂": "\\hat", "⃗": "\\vec", "̅": "\\overline", "̃": "\\tilde", "̇": "\\dot", "̄": "\\bar" };
const DELIMS: Record<string, string> = { "(": "(", ")": ")", "[": "[", "]": "]", "{": "\\{", "}": "\\}", "|": "|", "‖": "\\|", "⟨": "\\langle", "⟩": "\\rangle", "⌊": "\\lfloor", "⌋": "\\rfloor", "⌈": "\\lceil", "⌉": "\\rceil", "": "." };

function local(el: Element): string {
  const name = el.tagName.toLowerCase();
  return name.startsWith("m:") ? name.slice(2) : name;
}

function child(el: Element, name: string): Element | null {
  for (const c of Array.from(el.children)) if (local(c) === name) return c;
  return null;
}

function children(el: Element, name: string): Element[] {
  return Array.from(el.children).filter((c) => local(c) === name);
}

/** Valeur d'une propriété : <m:begChr m:val="{"/> ; absente → null, présente sans val → "". */
function prop(el: Element, propsName: string, name: string): string | null {
  const props = child(el, propsName);
  const p = props ? child(props, name) : null;
  if (!p) return null;
  return p.getAttribute("m:val") ?? p.getAttribute("val") ?? "";
}

function group(tex: string): string {
  return tex.length === 1 ? tex : `{${tex}}`;
}

function runText(text: string): string {
  if (text && !text.trim()) return "\\ ";
  if (HEBREW_RE.test(text)) {
    // Texte hébreu dans une formule (« אם n זוגי ») : \text{…}, en gardant les lettres latines en math.
    return text.replace(/([֐-׿יִ-ﭏ][֐-׿יִ-ﭏ\s'"״׳-]*)/g, (m) => {
      const trimmed = m.trimEnd();
      return `\\text{${trimmed}}${m.slice(trimmed.length)}`;
    });
  }
  // Deux espaces ou plus (« a_1=2,  a_2=3 ») : un vrai espacement, sinon KaTeX colle tout.
  return Array.from(text.replace(/ {2,}/g, "\u0001"))
    .map((ch) => (ch === "\u0001" ? "\\quad " : SYMBOLS[ch] ?? ch))
    .join("");
}

function delimiter(ch: string | null, fallback: string): string {
  const c = ch ?? fallback;
  return DELIMS[c] ?? c;
}

function convertD(el: Element): string {
  const beg = prop(el, "dpr", "begchr");
  const end = prop(el, "dpr", "endchr");
  const sep = prop(el, "dpr", "sepchr") ?? "|";
  const parts = children(el, "e");
  const inner = parts.map(convert).join(sep === "|" && parts.length > 1 ? " \\mid " : `${sep} `);
  const only = parts.length === 1 ? parts[0] : null;
  const content = only ? Array.from(only.children).filter((c) => !local(c).endsWith("pr")) : [];
  const arr = content.length === 1 && /^(eqarr|m)$/.test(local(content[0])) ? content[0] : null;
  if (arr && (beg ?? "(") === "{" && !end) return casesFrom(arr);
  return `\\left${delimiter(beg, "(")} ${inner} \\right${delimiter(end, ")")}`;
}

/** Lignes d'un tableau d'équations ou d'une matrice (cellules séparées par &). */
function eqRows(arr: Element): string[] {
  if (local(arr) === "m") {
    return children(arr, "mr").map((row) => children(row, "e").map((c) => convert(c).trim()).join(" & "));
  }
  return children(arr, "e").map((row) => convert(row).trim());
}

/** Runs séparés (« אם », « », « n », « », « זוגי ») : les espaces passent dans \text{…} pour KaTeX. */
function tidyLatex(tex: string): string {
  return tex
    .replace(/\\text\{([^}]*)\}-\\text\{/g, "\\text{$1-")
    .replace(/\\text\{([^}]*)\}(?:[ \t]|(?<!\\)\\ )+/g, "\\text{$1 }")
    .replace(/(?:[ \t]|(?<!\\)\\ )+\\text\{/g, "\\text{ ")
    .replace(/(?<!\\)(?:\\ ){2,}/g, "\\ ")
    .replace(/[ \t]+/g, " ")
    .trim();
}

/** Lignes d'une accolade : « formule & condition » ; sans « & », on coupe avant le premier \text{…}. */
function casesFrom(arr: Element): string {
  const rows = eqRows(arr).map((row) => {
    if (row.includes("&")) return row;
    const at = row.indexOf("\\text{");
    return at > 0 ? `${row.slice(0, at).replace(/(?:\s|(?<!\\)\\ )+$/, "")} & ${row.slice(at)}` : row;
  });
  return `\\begin{cases}\n${rows.join(" \\\\\n")}\n\\end{cases}`;
}

function convertNary(el: Element): string {
  const chr = prop(el, "narypr", "chr") ?? "∫";
  const op = NARY[chr] ?? runText(chr);
  const sub = child(el, "sub");
  const sup = child(el, "sup");
  const subTex = sub ? convert(sub) : "";
  const supTex = sup ? convert(sup) : "";
  return `${op}${subTex ? `_{${subTex}}` : ""}${supTex ? `^{${supTex}}` : ""} ${convertChild(el, "e")}`;
}

function convertChild(el: Element, name: string): string {
  const c = child(el, name);
  return c ? convert(c) : "";
}

function convertMatrix(el: Element): string {
  const rows = children(el, "mr").map((r) => children(r, "e").map(convert).join(" & "));
  return `\\begin{matrix}${rows.join(" \\\\ ")}\\end{matrix}`;
}

function convertAcc(el: Element): string {
  const chr = prop(el, "accpr", "chr") ?? "̂";
  return `${ACCENTS[chr] ?? "\\hat"}{${convertChild(el, "e")}}`;
}

function convertFunc(el: Element): string {
  const name = convertChild(el, "fname").trim();
  const known = /^(sin|cos|tan|cot|sec|csc|log|ln|exp|lim|max|min|sinh|cosh|tanh|arcsin|arccos|arctan|det|gcd)$/;
  const head = known.test(name) ? `\\${name}` : name.startsWith("\\") ? name : `\\operatorname{${name}}`;
  return `${head}${group(convertChild(el, "e"))}`;
}

function convertLimLow(el: Element): string {
  const base = convertChild(el, "e").trim();
  const lim = convertChild(el, "lim");
  if (/^\\?(lim|max|min)$/.test(base)) return `\\${base.replace("\\", "")}_{${lim}}`;
  return `\\underset{${lim}}{${base}}`;
}

function convert(el: Element): string {
  const name = local(el);
  if (name.endsWith("pr")) return "";
  switch (name) {
    case "r":
    case "t":
      return runText(textOf(el));
    case "ssub":
      return `${group(convertChild(el, "e"))}_${group(convertChild(el, "sub"))}`;
    case "ssup":
      return `${group(convertChild(el, "e"))}^${group(convertChild(el, "sup"))}`;
    case "ssubsup":
      return `${group(convertChild(el, "e"))}_${group(convertChild(el, "sub"))}^${group(convertChild(el, "sup"))}`;
    case "spre":
      return `{}_${group(convertChild(el, "sub"))}^${group(convertChild(el, "sup"))}${convertChild(el, "e")}`;
    case "f":
      return prop(el, "fpr", "type") === "lin"
        ? `${convertChild(el, "num")}/${convertChild(el, "den")}`
        : `\\frac{${convertChild(el, "num")}}{${convertChild(el, "den")}}`;
    case "rad": {
      const deg = convertChild(el, "deg");
      return `\\sqrt${deg ? `[${deg}]` : ""}{${convertChild(el, "e")}}`;
    }
    case "d":
      return convertD(el);
    case "eqarr":
      return `\\begin{aligned}${eqRows(el).join(" \\\\ ")}\\end{aligned}`;
    case "m":
      return convertMatrix(el);
    case "nary":
      return convertNary(el);
    case "func":
      return convertFunc(el);
    case "limlow":
      return convertLimLow(el);
    case "limupp":
      return `\\overset{${convertChild(el, "lim")}}{${convertChild(el, "e")}}`;
    case "acc":
      return convertAcc(el);
    case "bar":
      return prop(el, "barpr", "pos") === "bot" ? `\\underline{${convertChild(el, "e")}}` : `\\overline{${convertChild(el, "e")}}`;
    case "groupchr":
      return `\\underbrace{${convertChild(el, "e")}}`;
    default:
      return Array.from(el.childNodes).map((n) => (n.nodeType === 1 ? convert(n as Element) : "")).join("");
  }
}

/** Texte d'un run (le HTML de Word met <span>/<i> autour du texte, sans m:t). */
function textOf(el: Element): string {
  let out = "";
  el.childNodes.forEach((n) => {
    if (n.nodeType === 3) out += n.textContent ?? "";
    else if (n.nodeType === 1 && !local(n as Element).endsWith("pr")) out += textOf(n as Element);
  });
  // Retours à la ligne du source HTML = un espace ; les espaces insécables de Word sont voulus.
  return out.replace(/[ \t\r\n]+/g, " ").replace(/ /g, " ");
}

export type OmmlResult = { latex: string; display: boolean } | null;

/** Contenu d'un commentaire conditionnel `[if gte msEquation 12]>…<![endif]` → LaTeX. */
export function ommlCommentToLatex(commentData: string): OmmlResult {
  const start = commentData.indexOf(">");
  const end = commentData.lastIndexOf("<![endif]");
  if (start === -1) return null;
  const markup = commentData.slice(start + 1, end === -1 ? undefined : end);
  return ommlMarkupToLatex(markup);
}

export function ommlMarkupToLatex(markup: string): OmmlResult {
  const doc = new DOMParser().parseFromString(`<body>${markup}</body>`, "text/html");
  const para = doc.body.querySelector("m\\:omathpara");
  const maths = Array.from(doc.body.querySelectorAll("m\\:omath"));
  if (maths.length === 0) return null;
  const latex = maths
    .map((m) => tidyLatex(convert(m)))
    .filter(Boolean)
    .join(" \\\\ ");
  return latex ? { latex, display: !!para } : null;
}
