"""Texte riche du PDF : hébreu / latin mélangés, formules LaTeX dans la ligne, tableaux Markdown.

Remplace `FPDF.write_html`, qui reprend le sens d'écriture de l'appel précédent et inverse
l'hébreu ou les îlots latins. Ici :

1. le texte est découpé en atomes (caractères avec leur style, formules) dans l'ordre logique ;
2. les niveaux bidi sont calculés une fois par paragraphe (algorithme Unicode de fpdf2),
   chaque formule comptant comme un objet neutre, comme une formule KaTeX isolée à l'écran ;
3. les lignes sont coupées aux espaces selon la largeur mesurée ;
4. chaque ligne est remise dans l'ordre visuel (règle L2) puis dessinée par tronçons de même
   sens, avec un sens imposé à la mise en forme (HarfBuzz), sans rien deviner.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from io import BytesIO
from typing import Literal

from app.services import pdf_math
from app.services.pdf_math import Formula
from fpdf import FPDF
from fpdf.bidi import BidiParagraph
from fpdf.enums import TextDirection

OBJECT_CHAR = "\ufffc"
SCRIPT_SCALE = 0.7
FORMULA_PAD = 0.6
CELL_PAD = 1.5
CODE_SCALE = 0.9
CODE_PAD = 1.5
CODE_BG = (241, 245, 249)

# Même règle que MATH_RE dans frontend/src/utils/latexMarkup.ts.
_MATH_RE = re.compile(r"\$\$([\s\S]+?)\$\$|(?<![\\$])\$(?=[^\s$])([^$\n]*?[^\s$\\])\$(?![\d$])")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_SCRIPT = re.compile(r"[0-9]+|[a-zA-Z]")

VPos = Literal["", "sup", "sub"]


@dataclass(frozen=True)
class TextStyle:
    size: float = 11
    line_h: float = 7
    bold: bool = False
    color: tuple[int, int, int] = (15, 23, 42)


@dataclass
class Atom:
    char: str
    bold: bool = False
    vpos: VPos = ""
    formula: Formula | None = None
    mono: bool = False  # `code` dans la ligne, en Courier

    @property
    def is_space(self) -> bool:
        return self.formula is None and self.char == " "

    @property
    def style_key(self) -> tuple:
        return ("f",) if self.formula is not None else (self.bold, self.vpos, self.mono)


@dataclass
class Line:
    atoms: list[Atom]
    levels: list[int]
    width: float
    ascent: float
    descent: float

    @property
    def height(self) -> float:
        return self.ascent + self.descent


@dataclass
class Block:
    kind: Literal["line", "display", "table", "code"]
    text: str = ""
    rows: list[list[str]] = field(default_factory=list)


# --- Découpage d'un champ en blocs ------------------------------------------------------------


CODE_FENCE = "```"
_DIAGRAM_CHARS = re.compile(r"^[\s\d/\\|+\-_.^v<>]*$")
# Ligne de nœuds d'un arbre : un ou plusieurs nombres séparés par des espaces (« 10   30 »).
_NODES_LINE = re.compile(r"^\d+(\s+\d+)*$")


def split_blocks(text: str) -> list[Block]:
    """Blocs ``` et schémas ASCII (même règles que l'écran), formules centrées `$$ … $$`, tableaux, lignes."""
    blocks: list[Block] = []
    for kind, content in _code_segments(text or ""):
        if kind == "code":
            blocks.append(Block("code", text=content))
        else:
            blocks += _text_blocks(content)
    return blocks


def _code_segments(text: str) -> list[tuple[str, str]]:
    """Comme parseDisplayTextSegments (frontend/src/utils/codeBlockMarkup.ts)."""
    out: list[tuple[str, str]] = []
    pos = 0
    while True:
        start = text.find(CODE_FENCE, pos)
        end = text.find(CODE_FENCE, start + len(CODE_FENCE)) if start >= 0 else -1
        if start < 0 or end < 0:
            tail = text[pos:]
            out += _diagram_segments(tail.removeprefix("\n") if pos else tail)
            return [seg for seg in out if seg[0] == "code" or seg[1] != ""]
        out += _diagram_segments(_trim_newline(text[pos:start]))
        out.append(("code", _trim_newline(text[start + len(CODE_FENCE) : end])))
        pos = end + len(CODE_FENCE)


def _trim_newline(chunk: str) -> str:
    """Le saut de ligne collé à une clôture ``` ne fait pas une ligne vide."""
    return chunk.removeprefix("\n").removesuffix("\n")


def _is_diagram_line(line: str) -> bool:
    if not line.strip() or not _DIAGRAM_CHARS.match(line):
        return False
    return bool(re.search(r"[/\\]", line)) or bool(_NODES_LINE.match(line.strip()))


def _diagram_segments(text: str) -> list[tuple[str, str]]:
    """Comme splitTextForAsciiDiagrams (frontend/src/utils/asciiDiagramMarkup.ts) : arbres `/ \\` avec nombres."""
    if not text:
        return []
    lines = text.split("\n")
    kinds = ["blank" if not l.strip() else "diagram" if _is_diagram_line(l) else "text" for l in lines]
    for i, kind in enumerate(kinds):
        if kind != "blank":
            continue
        prev = next((k for k in reversed(kinds[:i]) if k != "blank"), None)
        nxt = next((k for k in kinds[i + 1 :] if k != "blank"), None)
        if prev == "diagram" and nxt == "diagram":
            kinds[i] = "diagram"
    out: list[tuple[str, str]] = []
    text_buf: list[str] = []
    diagram_buf: list[str] = []

    def flush_text() -> None:
        if text_buf:
            out.append(("text", "\n".join(text_buf)))
            text_buf.clear()

    def flush_diagram() -> None:
        if not diagram_buf:
            return
        has_branch = any(re.search(r"[/\\]", l) for l in diagram_buf)
        has_number = any(_NODES_LINE.match(l.strip()) for l in diagram_buf)
        if has_branch and has_number:
            flush_text()
            out.append(("code", "\n".join(diagram_buf)))
        else:
            text_buf.extend(diagram_buf)
        diagram_buf.clear()

    for line, kind in zip(lines, kinds):
        if kind in ("diagram", "blank"):
            flush_text()
            diagram_buf.append(line)
            continue
        flush_diagram()
        text_buf.append(line)
    flush_diagram()
    flush_text()
    return out or [("text", text)]


def _text_blocks(text: str) -> list[Block]:
    lines = text.split("\n")
    blocks: list[Block] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("$$") and not _closes_display(stripped):
            end = _display_end(lines, i + 1)
            if end is not None:
                body = "\n".join([stripped[2:], *lines[i + 1 : end], lines[end].strip()[:-2]])
                blocks.append(Block("display", text=body.strip()))
                i = end + 1
                continue
        if _is_single_display(stripped):
            blocks.append(Block("display", text=stripped[2:-2].strip()))
            i += 1
            continue
        if "|" in line and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            rows = [_table_cells(line)]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_table_cells(lines[i]))
                i += 1
            blocks.append(Block("table", rows=rows))
            continue
        blocks.append(Block("line", text=line))
        i += 1
    return blocks


def _closes_display(stripped: str) -> bool:
    return len(stripped) > 4 and stripped.endswith("$$")


def _is_single_display(stripped: str) -> bool:
    return (
        stripped.startswith("$$")
        and _closes_display(stripped)
        and "$$" not in stripped[2:-2]
    )


def _display_end(lines: list[str], start: int) -> int | None:
    for j in range(start, len(lines)):
        if lines[j].strip().endswith("$$"):
            return j
    return None


def _table_cells(line: str) -> list[str]:
    body = line.strip()
    body = body.removeprefix("|")
    body = body.removesuffix("|")
    return [cell.strip() for cell in body.split("|")]


# --- Atomes -----------------------------------------------------------------------------------


def _pt_to_mm(size: float) -> float:
    return size * 25.4 / 72


class RichText:
    def __init__(self, pdf: FPDF, family: str) -> None:
        self.pdf = pdf
        self.family = family

    # Découpage logique

    def atoms(self, text: str, style: TextStyle) -> list[Atom]:
        out: list[Atom] = []
        pos = 0
        for match in _MATH_RE.finditer(text):
            out += self._text_atoms(text[pos : match.start()], style)
            display = match.group(1) is not None
            tex = (match.group(1) if display else match.group(2)).strip()
            formula = pdf_math.render(tex, style.size, display, style.color)
            if formula is None:
                out += [Atom(ch, style.bold) for ch in match.group(0)]
            else:
                out.append(Atom(OBJECT_CHAR, formula=formula))
            pos = match.end()
        out += self._text_atoms(text[pos:], style)
        return out

    def _text_atoms(self, text: str, style: TextStyle) -> list[Atom]:
        """`**gras**`, `` `code` ``, `\\x` (caractère littéral), `n^2` / `x_{i}` (exposant / indice, comme avant)."""
        out: list[Atom] = []
        opened = False
        bold = style.bold
        i = 0
        while i < len(text):
            ch = text[i]
            close = text.find("`", i + 1) if ch == "`" else -1
            if close > i + 1:
                out += [Atom(c, bold, mono=_latin1(c)) for c in text[i + 1 : close]]
                i = close + 1
                continue
            if text.startswith("**", i) and (opened or "**" in text[i + 2 :]):
                opened = not opened
                bold = style.bold or opened
                i += 2
                continue
            if ch == "\\" and i + 1 < len(text):
                out.append(Atom(text[i + 1], bold))
                i += 2
                continue
            if ch in "^_" and i > 0:
                script = _read_script(text, i + 1)
                if script:
                    content, nxt = script
                    vpos: VPos = "sup" if ch == "^" else "sub"
                    out += [Atom(c, bold, vpos) for c in content]
                    i = nxt
                    continue
            out.append(Atom(" " if ch == "\t" else ch, bold))
            i += 1
        return out

    # Mesures

    def _set_font(self, atom: Atom, style: TextStyle) -> None:
        size = style.size * (SCRIPT_SCALE if atom.vpos else 1)
        family = "Courier" if atom.mono else self.family
        self.pdf.set_font(family, style="B" if atom.bold else "", size=size)

    def _chunk_width(self, atoms: list[Atom], style: TextStyle) -> float:
        width = 0.0
        for chunk in _style_chunks(atoms):
            first = chunk[0]
            if first.formula is not None:
                width += sum(a.formula.width for a in chunk)
                continue
            self._set_font(first, style)
            width += self.pdf.get_string_width("".join(a.char for a in chunk))
        return width

    # Lignes

    def layout(self, text: str, width: float, *, rtl: bool, style: TextStyle) -> list[Line]:
        atoms = self.atoms(text, style)
        if not atoms:
            return [self._line([], [], 0.0, style)]
        levels = _levels(atoms, rtl)
        lines: list[Line] = []
        current: list[int] = []
        current_w = 0.0
        for word in _words(atoms):
            word_w = self._chunk_width([atoms[k] for k in word], style)
            if current and current_w + word_w > width + 0.01:
                lines.append(self._finish(atoms, levels, current, current_w, rtl, style))
                current, current_w = [], 0.0
            if not current and word_w > width:
                for piece in self._split_long(atoms, word, width, style):
                    if current:
                        lines.append(self._finish(atoms, levels, current, current_w, rtl, style))
                    current = piece
                    current_w = self._chunk_width([atoms[k] for k in piece], style)
                continue
            current += word
            current_w += word_w
        lines.append(self._finish(atoms, levels, current, current_w, rtl, style))
        return lines

    def _split_long(self, atoms: list[Atom], word: list[int], width: float, style: TextStyle):
        piece: list[int] = []
        for k in word:
            if piece and self._chunk_width([atoms[j] for j in piece + [k]], style) > width:
                yield piece
                piece = []
            piece.append(k)
        if piece:
            yield piece

    def _finish(
        self, atoms: list[Atom], levels: list[int], idx: list[int], width: float, rtl: bool, style: TextStyle
    ) -> Line:
        while idx and atoms[idx[-1]].is_space:
            idx = idx[:-1]
        while idx and atoms[idx[0]].is_space:
            idx = idx[1:]
        line_atoms = [atoms[k] for k in idx]
        line_levels = [levels[k] for k in idx]
        return self._line(line_atoms, line_levels, self._chunk_width(line_atoms, style), style)

    def _line(self, atoms: list[Atom], levels: list[int], width: float, style: TextStyle) -> Line:
        fs = _pt_to_mm(style.size)
        ascent = 0.5 * style.line_h + 0.3 * fs
        descent = style.line_h - ascent
        for atom in atoms:
            if atom.formula is not None:
                ascent = max(ascent, atom.formula.ascent + FORMULA_PAD)
                descent = max(descent, atom.formula.descent + FORMULA_PAD)
        return Line(atoms, levels, width, ascent, descent)

    # Dessin

    def draw_line(self, line: Line, x: float, top: float, style: TextStyle) -> None:
        baseline = top + line.ascent
        order = _visual_order(line.levels)
        visual = [(line.atoms[k], line.levels[k]) for k in order]
        cursor = x
        for run in _runs(visual):
            atom, level = run[0]
            if atom.formula is not None:
                for a, _ in run:
                    self._draw_formula(a.formula, cursor, baseline)
                    cursor += a.formula.width
                continue
            rtl_run = level % 2 == 1
            chars = [a.char for a, _ in run]
            # HarfBuzz attend l'ordre logique ; Courier (sans mise en forme) se dessine dans l'ordre visuel.
            text = "".join(reversed(chars) if rtl_run and not atom.mono else chars)
            cursor += self._draw_text(text, atom, rtl_run, cursor, baseline, style)
        self.pdf.set_text_shaping(use_shaping_engine=True, direction=None)

    def _draw_text(
        self, text: str, atom: Atom, rtl: bool, x: float, baseline: float, style: TextStyle
    ) -> float:
        pdf = self.pdf
        self._set_font(atom, style)
        pdf.set_text_color(*style.color)
        if atom.mono:  # police de base : pas de mise en forme HarfBuzz
            pdf.set_text_shaping(use_shaping_engine=False)
        else:
            pdf.set_text_shaping(use_shaping_engine=True, direction="rtl" if rtl else "ltr")
        width = pdf.get_string_width(text)
        base_fs = _pt_to_mm(style.size)
        shift = {"sup": -0.35 * base_fs, "sub": 0.18 * base_fs}.get(atom.vpos, 0.0)
        fs = pdf.font_size
        pdf.set_xy(x, baseline + shift - 0.8 * fs)
        margin, pdf.c_margin = pdf.c_margin, 0
        try:
            pdf.cell(w=width, h=fs, text=text)
        finally:
            pdf.c_margin = margin
            _restore_main_font(pdf)
        return width

    def _draw_formula(self, formula: Formula, x: float, baseline: float) -> None:
        self.pdf.image(BytesIO(formula.svg), x=x, y=baseline - formula.ascent, w=formula.width)

    def _new_page_if_needed(self, height: float) -> None:
        pdf = self.pdf
        if (
            pdf.auto_page_break
            and pdf.get_y() + height > pdf.page_break_trigger
            and pdf.get_y() > pdf.t_margin + 0.5
        ):
            pdf.add_page()

    # API

    def paragraph(
        self,
        text: str,
        *,
        x: float,
        width: float,
        align: str,
        rtl: bool,
        style: TextStyle,
    ) -> None:
        """Écrit le texte à partir de pdf.y ; chaque `\\n` commence une ligne. Laisse pdf.y sous le texte."""
        for part in (text or "").split("\n"):
            for line in self.layout(part, width, rtl=rtl, style=style):
                self._new_page_if_needed(line.height)
                top = self.pdf.get_y()
                offset = width - line.width if align == "R" else (width - line.width) / 2 if align == "C" else 0
                self.draw_line(line, x + max(0.0, offset), top, style)
                self.pdf.set_xy(self.pdf.l_margin, top + line.height)

    def display(self, tex: str, *, x: float, width: float, style: TextStyle) -> None:
        """Formule centrée sur sa propre ligne ; texte brut si ziamath ne la lit pas."""
        formula = pdf_math.render(tex, style.size, True, style.color)
        if formula is None:
            self.paragraph(f"$${tex}$$", x=x, width=width, align="C", rtl=False, style=style)
            return
        scale = min(1.0, width / formula.width) if formula.width else 1.0
        height = formula.height * scale + 2 * FORMULA_PAD
        self._new_page_if_needed(height)
        top = self.pdf.get_y()
        w = formula.width * scale
        self.pdf.image(BytesIO(formula.svg), x=x + (width - w) / 2, y=top + FORMULA_PAD, w=w)
        self.pdf.set_xy(self.pdf.l_margin, top + height)

    # Blocs de code et schémas ASCII : chasse fixe, de gauche à droite, fond gris (comme l'écran)

    def _code_lines(self, text: str, width: float, style: TextStyle) -> list[tuple[str, bool]]:
        """(ligne, police à chasse fixe ?) ; coupe les lignes trop longues sans toucher aux espaces."""
        out: list[tuple[str, bool]] = []
        for raw in text.split("\n"):
            mono = _latin1(raw)
            self._set_code_font(mono, style)
            line = raw
            while line and self.pdf.get_string_width(line) > width:
                cut = len(line) - 1
                while cut > 1 and self.pdf.get_string_width(line[:cut]) > width:
                    cut -= 1
                out.append((line[:cut], mono))
                line = line[cut:]
            out.append((line, mono))
        return out

    def _set_code_font(self, mono: bool, style: TextStyle) -> None:
        size = style.size * CODE_SCALE
        if mono:
            self.pdf.set_font("Courier", size=size)
        else:
            self.pdf.set_font(self.family, size=size)

    def code(self, text: str, *, x: float, width: float, style: TextStyle) -> None:
        pdf = self.pdf
        line_h = _pt_to_mm(style.size * CODE_SCALE) * 1.35
        lines = self._code_lines(text, width - 2 * CODE_PAD, style)
        pdf.ln(1)
        total = len(lines) * line_h + 2 * CODE_PAD
        if total <= pdf.page_break_trigger - pdf.t_margin:  # schéma entier sur une page s'il y tient
            self._new_page_if_needed(total)
        for n, (line, mono) in enumerate(lines):
            top_pad = CODE_PAD if n == 0 else 0
            bottom_pad = CODE_PAD if n == len(lines) - 1 else 0
            height = top_pad + line_h + bottom_pad
            self._new_page_if_needed(height)
            top = pdf.get_y()
            pdf.set_fill_color(*CODE_BG)
            pdf.rect(x, top, width, height, style="F")
            self._set_code_font(mono, style)
            pdf.set_text_color(*style.color)
            if mono:  # police de base : pas de mise en forme HarfBuzz
                pdf.set_text_shaping(use_shaping_engine=False)
            else:
                pdf.set_text_shaping(use_shaping_engine=True, direction="ltr")
            pdf.set_xy(x + CODE_PAD, top + top_pad)
            margin, pdf.c_margin = pdf.c_margin, 0
            try:
                pdf.cell(w=width - 2 * CODE_PAD, h=line_h, text=line)
            finally:
                pdf.c_margin = margin
                _restore_main_font(pdf)
            pdf.set_xy(pdf.l_margin, top + height)
        pdf.set_text_shaping(use_shaping_engine=True, direction=None)
        pdf.ln(1)

    # Tableaux

    def _column_widths(self, rows: list[list[str]], width: float, style: TextStyle) -> list[float]:
        cols = max(len(r) for r in rows)
        natural = [0.0] * cols
        for r_i, row in enumerate(rows):
            cell_style = _header_style(style) if r_i == 0 else style
            for c, cell in enumerate(row):
                w = self._chunk_width(self.atoms(cell, cell_style), cell_style) + 2 * CELL_PAD + 0.5
                natural[c] = max(natural[c], w)
        total = sum(natural)
        if total <= width:
            return natural
        fair = width / cols
        small = [w for w in natural if w <= fair]
        rest = width - sum(small)
        big_total = sum(w for w in natural if w > fair)
        return [w if w <= fair else rest * w / big_total for w in natural]

    def _table_layout(self, rows, width, rtl, style):
        widths = self._column_widths(rows, width, style)
        laid = []
        for r_i, row in enumerate(rows):
            cell_style = _header_style(style) if r_i == 0 else style
            cells = [
                self.layout(row[c] if c < len(row) else "", widths[c] - 2 * CELL_PAD, rtl=rtl, style=cell_style)
                for c in range(len(widths))
            ]
            height = max(sum(line.height for line in lines) for lines in cells) + 2 * CELL_PAD * 0.5
            laid.append((cells, height, cell_style))
        return widths, laid

    def table(self, rows: list[list[str]], *, x: float, width: float, rtl: bool, style: TextStyle) -> None:
        widths, laid = self._table_layout(rows, width, rtl, style)
        pdf = self.pdf
        total_w = sum(widths)
        left = x + (width - total_w) if rtl else x
        pdf.ln(1)
        for r_i, (cells, height, cell_style) in enumerate(laid):
            self._new_page_if_needed(height)
            top = pdf.get_y()
            pdf.set_draw_color(148, 163, 184)
            pdf.set_line_width(0.2)
            col_x = left + total_w if rtl else left
            for c, lines in enumerate(cells):
                col_x = col_x - widths[c] if rtl else col_x
                if r_i == 0:
                    pdf.set_fill_color(241, 245, 249)
                    pdf.rect(col_x, top, widths[c], height, style="DF")
                else:
                    pdf.rect(col_x, top, widths[c], height, style="D")
                y = top + CELL_PAD * 0.5
                inner = widths[c] - 2 * CELL_PAD
                for line in lines:
                    offset = inner - line.width if rtl else 0
                    self.draw_line(line, col_x + CELL_PAD + max(0.0, offset), y, cell_style)
                    y += line.height
                if not rtl:
                    col_x += widths[c]
            pdf.set_xy(pdf.l_margin, top + height)
        pdf.ln(1)



def _restore_main_font(pdf: FPDF) -> None:
    """Après un glyphe de la police de repli (✓), fpdf2 2.8 laisse `current_font` sur celle-ci
    alors que `font_family` n'a pas changé : `set_font` ne la remplace plus, et la suite
    sortirait en STIX, sans hébreu."""
    key = pdf.font_family + pdf.font_style
    if key in pdf.fonts and pdf.current_font is not pdf.fonts[key]:
        pdf.current_font = pdf.fonts[key]
        pdf.current_font_is_set_on_page = False


def _latin1(text: str) -> bool:
    """Courier (police de base du PDF) ne connaît que le latin-1."""
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return True


def _header_style(style: TextStyle) -> TextStyle:
    return TextStyle(size=style.size, line_h=style.line_h, bold=True, color=style.color)


def _read_script(text: str, start: int) -> tuple[str, int] | None:
    """Exposant / indice hors formule, comme avant : `^2`, `^{n+1}`, `_i`."""
    if start >= len(text):
        return None
    if text[start] == "{":
        end = text.find("}", start + 1)
        if end == -1:
            return None
        return text[start + 1 : end], end + 1
    match = _SCRIPT.match(text, start)
    if not match:
        return None
    return match.group(0), match.end()


def _style_chunks(atoms: list[Atom]) -> list[list[Atom]]:
    chunks: list[list[Atom]] = []
    for atom in atoms:
        if chunks and chunks[-1][0].style_key == atom.style_key:
            chunks[-1].append(atom)
            continue
        chunks.append([atom])
    return chunks


def _words(atoms: list[Atom]) -> list[list[int]]:
    """Mots séparés par les espaces ; chaque espace est rattaché au mot qui le suit."""
    words: list[list[int]] = []
    current: list[int] = []
    for k, atom in enumerate(atoms):
        if atom.is_space and current and not atoms[current[-1]].is_space:
            words.append(current)
            current = []
        current.append(k)
    if current:
        words.append(current)
    return words


def _levels(atoms: list[Atom], rtl: bool) -> list[int]:
    text = "".join(a.char for a in atoms)
    base = TextDirection.RTL if rtl else TextDirection.LTR
    chars = BidiParagraph(text=text, base_direction=base).get_characters_with_embedding_level()
    if len(chars) != len(atoms):
        return [1 if rtl else 0] * len(atoms)
    levels = [c.embedding_level for c in chars]
    # L1 : les espaces en fin de paragraphe reprennent le niveau de base.
    k = len(atoms) - 1
    while k >= 0 and atoms[k].is_space:
        levels[k] = 1 if rtl else 0
        k -= 1
    return levels


def _visual_order(levels: list[int]) -> list[int]:
    """Règle L2 : du niveau le plus haut au plus bas impair, inverser chaque suite de niveau ≥ n."""
    order = list(range(len(levels)))
    if not levels:
        return order
    highest = max(levels)
    lowest_odd = min(level for level in levels) | 1
    for level in range(highest, lowest_odd - 1, -1):
        k = 0
        while k < len(order):
            if levels[order[k]] >= level:
                end = k
                while end < len(order) and levels[order[end]] >= level:
                    end += 1
                order[k:end] = reversed(order[k:end])
                k = end
            else:
                k += 1
    return order


def _runs(visual: list[tuple[Atom, int]]) -> list[list[tuple[Atom, int]]]:
    runs: list[list[tuple[Atom, int]]] = []
    for atom, level in visual:
        if runs:
            prev, prev_level = runs[-1][0]
            same_dir = atom.formula is not None or prev_level % 2 == level % 2
            if prev.style_key == atom.style_key and same_dir:
                runs[-1].append((atom, level))
                continue
        runs.append([(atom, level)])
    return runs
