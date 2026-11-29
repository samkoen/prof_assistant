"""Texte d'un fichier Word (.docx) : paragraphes, tableaux et formules, dans l'ordre du document.

Gemini refuse un .docx brut (erreur 500) : on lui envoie ce texte à la place.
"""

import re
import zipfile
from io import BytesIO
from xml.etree import ElementTree

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"

_DOCUMENT_PART = "word/document.xml"
_MAX_XML_BYTES = 40 * 1024 * 1024
_BLANK_LINE_RE = re.compile(r"_{6,}")
_SKIPPED = {f"{_MC}Fallback", f"{_W}pPr", f"{_W}rPr", f"{_W}tblPr", f"{_W}tcPr", f"{_W}instrText", f"{_W}del"}


def _document_root(data: bytes) -> ElementTree.Element | None:
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            if archive.getinfo(_DOCUMENT_PART).file_size > _MAX_XML_BYTES:
                return None
            xml = archive.read(_DOCUMENT_PART)
        # Pas de DTD dans un docx légitime : on refuse pour éviter l'expansion d'entités.
        if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
            return None
        return ElementTree.fromstring(xml)
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, OSError):
        return None


def _wrap(text: str) -> str:
    return text if len(text) <= 1 else f"({text})"


def _math_children(node: ElementTree.Element, name: str) -> str:
    child = node.find(f"{_M}{name}")
    return _math(child) if child is not None else ""


def _math_delimited(node: ElementTree.Element) -> str:
    props = node.find(f"{_M}dPr")
    begin, end = "(", ")"
    if props is not None:
        beg_el, end_el = props.find(f"{_M}begChr"), props.find(f"{_M}endChr")
        begin = beg_el.get(f"{_M}val", "") if beg_el is not None else begin
        end = end_el.get(f"{_M}val", "") if end_el is not None else end
    inner = ", ".join(_math(e) for e in node.findall(f"{_M}e"))
    return f"{begin}{inner}{end}"


def _math(node: ElementTree.Element) -> str:
    """Formule Word (OMML) en texte lisible : a_(n-1), x^2, (a)/(b), un cas par ligne."""
    tag = node.tag
    if tag == f"{_M}t":
        return node.text or ""
    if tag == f"{_M}sSub":
        return f"{_math_children(node, 'e')}_{_wrap(_math_children(node, 'sub'))}"
    if tag == f"{_M}sSup":
        return f"{_math_children(node, 'e')}^{_wrap(_math_children(node, 'sup'))}"
    if tag == f"{_M}sSubSup":
        base, sub, sup = (_math_children(node, n) for n in ("e", "sub", "sup"))
        return f"{base}_{_wrap(sub)}^{_wrap(sup)}"
    if tag == f"{_M}f":
        return f"({_math_children(node, 'num')})/({_math_children(node, 'den')})"
    if tag == f"{_M}rad":
        return f"sqrt({_math_children(node, 'e')})"
    if tag == f"{_M}d":
        return _math_delimited(node)
    if tag == f"{_M}eqArr":
        return "\n".join(_math(e) for e in node.findall(f"{_M}e"))
    if tag == f"{_M}m":
        return "\n".join(_math(row) for row in node.findall(f"{_M}mr"))
    if tag == f"{_M}mr":
        return " ".join(_math(e) for e in node.findall(f"{_M}e"))
    if tag.endswith("Pr"):
        return ""
    return "".join(_math(child) for child in node)


def _inline(node: ElementTree.Element) -> str:
    """Texte d'un paragraphe : runs, tabulations, retours à la ligne et formules."""
    tag = node.tag
    if tag in _SKIPPED:
        return ""
    if tag == f"{_W}t":
        return node.text or ""
    if tag == f"{_W}tab":
        return "\t"
    if tag in (f"{_W}br", f"{_W}cr"):
        return "\n"
    if tag in (f"{_M}oMath", f"{_M}oMathPara"):
        return _math(node)
    if tag == f"{_W}txbxContent":
        return "\n" + "\n".join(_blocks(node)) + "\n"
    return "".join(_inline(child) for child in node)


def _cell_text(cell: ElementTree.Element) -> str:
    return "\n".join(_blocks(cell)).strip()


def _is_multiline(cells: list[str]) -> bool:
    return any("\n" in cell for cell in cells)


def _stacked(cells: list[str], labels: list[str] | None = None) -> list[str]:
    """Cellules sur plusieurs lignes (code côte à côte) : l'une sous l'autre, précédées de leur titre."""
    lines: list[str] = []
    for col, cell in enumerate(cells):
        if labels and labels[col]:
            lines.append(f"{labels[col]}:")
        lines.extend([cell, ""])
    return lines


def _table_lines(table: ElementTree.Element) -> list[str]:
    rows = [[_cell_text(cell) for cell in row.findall(f"{_W}tc")] for row in table.findall(f"{_W}tr")]
    rows = [cells for cells in rows if any(cells)]
    lines: list[str] = []
    index = 0
    while index < len(rows):
        cells = rows[index]
        following = rows[index + 1] if index + 1 < len(rows) else None
        if _is_multiline(cells):
            lines.extend(_stacked(cells))
        elif following and _is_multiline(following) and len(following) == len(cells):
            # Ligne de titres (« אפשרות א' | אפשרות ב' ») au-dessus de cellules de code.
            lines.extend(_stacked(following, cells))
            index += 1
        else:
            lines.append(" | ".join(cells))
        index += 1
    return lines


def _blocks(parent: ElementTree.Element) -> list[str]:
    """Paragraphes et tableaux d'un conteneur (corps, cellule, zone de texte), dans l'ordre."""
    out: list[str] = []
    for child in parent:
        tag = child.tag
        if tag in _SKIPPED:
            continue
        if tag == f"{_W}p":
            out.append(_inline(child))
        elif tag == f"{_W}tbl":
            out.extend(_table_lines(child))
        else:
            out.extend(_blocks(child))
    return out


def docx_to_text(data: bytes) -> str:
    """Texte complet du document ; chaîne vide si le fichier n'est pas un docx lisible."""
    root = _document_root(data)
    body = root.find(f"{_W}body") if root is not None else None
    if body is None:
        return ""
    text = "\n".join(line.rstrip() for line in _blocks(body))
    text = _BLANK_LINE_RE.sub("______", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()
