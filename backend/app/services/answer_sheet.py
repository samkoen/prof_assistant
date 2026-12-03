"""Feuille de réponses à cocher (dernière page de chaque copie), lisible par scan en phase 3.

La géométrie dépend seulement des lignes (nombre de questions et d'options), du sens (`rtl`)
et de `layout_version` : le lecteur recalcule les mêmes positions sans rien stocker d'autre.
Toutes les mesures sont en millimètres, origine en haut à gauche d'une page A4.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

import segno
from fpdf import FPDF

from app.services import exam_pdf
from app.services.exam_pdf import PALETTE_BW, PdfLayout, _create_pdf, _write_text

SHEET_LAYOUT_VERSION = 1

PAGE_W = 210.0
PAGE_H = 297.0
MARKER = 8.0
MARKER_INSET = 10.0
QR_X = 22.0
QR_Y = 12.0
QR_SIZE = 26.0
GRID_TOP = 80.0
GRID_BOTTOM = 272.0
ROW_H = 8.5
COLUMNS = 2
COLUMN_X = (20.0, 105.0)
NUMBER_W = 12.0
FIRST_BOX_DX = 14.0
BOX = 5.5
BOX_PITCH = 7.5
MAX_OPTIONS = 9
ROWS_PER_COLUMN = int((GRID_BOTTOM - GRID_TOP) // ROW_H)
ROWS_PER_SHEET = ROWS_PER_COLUMN * COLUMNS

Box = tuple[float, float, float, float]  # x, y, largeur, hauteur


@dataclass(frozen=True)
class SheetRow:
    number: int  # numéro de la question dans la version imprimée
    option_count: int
    multiple: bool


@dataclass(frozen=True)
class PlacedRow:
    row: SheetRow
    number_box: Box
    boxes: list[Box]


@dataclass(frozen=True)
class SheetPage:
    sheet_no: int  # 1, 2… (une seconde feuille au-delà de ROWS_PER_SHEET questions)
    rows: list[PlacedRow]


def corner_markers() -> list[Box]:
    """Quatre carrés noirs aux coins, toujours aux mêmes positions."""
    far_x = PAGE_W - MARKER_INSET - MARKER
    far_y = PAGE_H - MARKER_INSET - MARKER
    return [
        (MARKER_INSET, MARKER_INSET, MARKER, MARKER),
        (far_x, MARKER_INSET, MARKER, MARKER),
        (MARKER_INSET, far_y, MARKER, MARKER),
        (far_x, far_y, MARKER, MARKER),
    ]


def qr_box() -> Box:
    return (QR_X, QR_Y, QR_SIZE, QR_SIZE)


def qr_payload(public_code: str, sheet_no: int) -> str:
    return f"EX{SHEET_LAYOUT_VERSION}:{public_code}:{sheet_no}"


def _mirror(box: Box, rtl: bool) -> Box:
    x, y, w, h = box
    return (PAGE_W - x - w, y, w, h) if rtl else box


def _place(row: SheetRow, slot: int, rtl: bool) -> PlacedRow:
    column, line = divmod(slot, ROWS_PER_COLUMN)
    x0 = COLUMN_X[column]
    top = GRID_TOP + line * ROW_H
    box_y = top + (ROW_H - BOX) / 2
    number_box = _mirror((x0, top, NUMBER_W, ROW_H), rtl)
    boxes = [
        _mirror((x0 + FIRST_BOX_DX + i * BOX_PITCH, box_y, BOX, BOX), rtl) for i in range(row.option_count)
    ]
    return PlacedRow(row, number_box, boxes)


def layout_sheets(rows: list[SheetRow], *, rtl: bool, layout_version: int = SHEET_LAYOUT_VERSION) -> list[SheetPage]:
    """Positions des cases ; en hébreu la première colonne et la case « א » sont à droite."""
    if layout_version != SHEET_LAYOUT_VERSION:
        raise ValueError(f"layout_version {layout_version} inconnue")
    if any(r.option_count > MAX_OPTIONS for r in rows):
        raise ValueError(f"plus de {MAX_OPTIONS} options")
    pages = []
    for start in range(0, len(rows), ROWS_PER_SHEET):
        chunk = rows[start:start + ROWS_PER_SHEET]
        placed = [_place(row, slot, rtl) for slot, row in enumerate(chunk)]
        pages.append(SheetPage(sheet_no=len(pages) + 1, rows=placed))
    return pages


def sheet_rows(question_order: list[int], option_orders: dict[str, list[int]], answer_key: dict[str, dict]) -> list[SheetRow]:
    """Une ligne par QCM, numérotée comme dans la version (questions ouvertes comprises dans la numérotation)."""
    rows = []
    for number, qid in enumerate(question_order, start=1):
        order = option_orders.get(str(qid))
        if not order:
            continue
        multiple = bool(answer_key.get(str(qid), {}).get("multiple"))
        rows.append(SheetRow(number=number, option_count=len(order), multiple=multiple))
    return rows


# --- Dessin ---------------------------------------------------------------------------------

_SHEET_TEXT = {
    "he": {
        "title": "גיליון תשובות",
        "version": "גרסה {v}",
        "sheet": "דף {n} מתוך {t}",
        "student": "שם: ______________________     ת.ז.: ________________     כיתה: __________",
        "how": "יש למלא את המשבצת של התשובה הנבחרת במלואה, בעט כהה.",
        "cancel": "לביטול סימון: יש להקיף את המשבצת בעיגול. המורה יבדוק את השאלה ידנית.",
        "multiple": "* בשאלות המסומנות בכוכבית ייתכנו כמה תשובות נכונות.",
    },
    "fr": {
        "title": "Feuille de réponses",
        "version": "Version {v}",
        "sheet": "Feuille {n} / {t}",
        "student": "Nom : ______________________     N° : ________________     Classe : __________",
        "how": "Remplir entièrement la case de la réponse choisie, au stylo foncé.",
        "cancel": "Pour annuler : entourer la case. L'enseignant vérifiera la question.",
        "multiple": "* Questions marquées d'une étoile : plusieurs réponses possibles.",
    },
    "ru": {
        "title": "Бланк ответов",
        "version": "Вариант {v}",
        "sheet": "Лист {n} / {t}",
        "student": "ФИО: ______________________     ID: ________________     Класс: __________",
        "how": "Полностью закрасьте клетку выбранного ответа тёмной ручкой.",
        "cancel": "Чтобы отменить: обведите клетку кружком. Преподаватель проверит вопрос.",
        "multiple": "* Вопросы со звёздочкой: возможно несколько верных ответов.",
    },
    "en": {
        "title": "Answer sheet",
        "version": "Version {v}",
        "sheet": "Sheet {n} / {t}",
        "student": "Name: ______________________     ID: ________________     Class: __________",
        "how": "Fill the box of the chosen answer completely, with a dark pen.",
        "cancel": "To cancel: circle the box. The teacher will check the question.",
        "multiple": "* Questions marked with a star may have several correct answers.",
    },
}
LETTER_GRAY = (170, 170, 170)
INK = (15, 23, 42)


def _texts(layout: PdfLayout) -> dict[str, str]:
    return _SHEET_TEXT.get(layout.lang, _SHEET_TEXT["en"])


def _draw_qr(pdf: FPDF, payload: str) -> None:
    qr = segno.make(payload, error="m", micro=False)
    buf = BytesIO()
    qr.save(buf, kind="png", scale=10, border=0)
    buf.seek(0)
    x, y, w, h = qr_box()
    pdf.image(buf, x=x, y=y, w=w, h=h)


def _draw_header(pdf: FPDF, layout: PdfLayout, title: str, label: str, page: SheetPage, total: int, any_multiple: bool) -> None:
    texts = _texts(layout)
    left, right = pdf.l_margin, pdf.r_margin
    pdf.set_left_margin(QR_X + QR_SIZE + 6)
    pdf.set_y(QR_Y)
    _write_text(pdf, f"{texts['title']} — {texts['version'].format(v=label)}", layout, size=15, h=8, style="B", color=INK)
    _write_text(pdf, title, layout, size=10, h=6, color=INK)
    if total > 1:
        _write_text(pdf, texts["sheet"].format(n=page.sheet_no, t=total), layout, size=9, h=5, color=INK)
    pdf.set_left_margin(left)
    pdf.set_right_margin(right)
    pdf.set_y(QR_Y + QR_SIZE + 5)
    _write_text(pdf, texts["student"], layout, size=11, h=8, color=INK)
    pdf.ln(1)
    _write_text(pdf, texts["how"], layout, size=9, h=5, color=INK)
    _write_text(pdf, texts["cancel"], layout, size=9, h=5, color=INK)
    if any_multiple:
        _write_text(pdf, texts["multiple"], layout, size=9, h=5, color=INK)


def _draw_row(pdf: FPDF, layout: PdfLayout, placed: PlacedRow) -> None:
    family = exam_pdf.FONT_FAMILY
    x, y, w, h = placed.number_box
    number = f"{placed.row.number}{'*' if placed.row.multiple else ''}"
    pdf.set_font(family, "B", 10)
    pdf.set_text_color(*INK)
    pdf.set_xy(x, y)
    pdf.cell(w, h, number, align="L" if layout.rtl else "R")
    pdf.set_draw_color(*INK)
    pdf.set_line_width(0.3)
    for index, (bx, by, bw, bh) in enumerate(placed.boxes):
        pdf.rect(bx, by, bw, bh, style="D")
        pdf.set_font(family, "", 6.5)
        pdf.set_text_color(*LETTER_GRAY)
        pdf.set_xy(bx, by)
        pdf.cell(bw, bh, exam_pdf._option_label(index, layout), align="C")


def build_answer_sheets(
    *,
    layout: PdfLayout,
    title: str,
    label: str,
    public_code: str,
    rows: list[SheetRow],
) -> bytes | None:
    """Feuilles de réponses d'une version (None s'il n'y a aucun QCM)."""
    if not rows:
        return None
    pages = layout_sheets(rows, rtl=layout.rtl)
    pdf = _create_pdf(layout, PALETTE_BW)
    pdf.set_auto_page_break(auto=False)
    pdf.numbered_at_end = True  # pas de pied « page x » sur la feuille
    any_multiple = any(r.multiple for r in rows)
    for page in pages:
        pdf.add_page()
        pdf.set_fill_color(0, 0, 0)
        for x, y, w, h in corner_markers():
            pdf.rect(x, y, w, h, style="F")
        _draw_qr(pdf, qr_payload(public_code, page.sheet_no))
        _draw_header(pdf, layout, title, label, page, len(pages), any_multiple)
        for placed in page.rows:
            _draw_row(pdf, layout, placed)
    out = BytesIO()
    pdf.output(out)
    return out.getvalue()
