"""Génération PDF d'un examen — version élève (sans réponses) ou professeur."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from app.models.enums import ExamQuestionsLanguage, QuestionType
from app.models.exam import Exam, ExamSection, Question
from app.schemas.pdf_header import PdfHeaderFields, PdfStudentFields
from app.services import pdf_math
from app.services.exam_sections import group_questions_by_section, scoring_rules
from app.services.pdf_rich_text import RichText, TextStyle, split_blocks
from app.services.question_media import local_path_from_image_url, open_image_for_pdf
from app.services.scoring import exam_max_score
from app.utils.content_direction import (
    content_dir_for_question_text,
    first_non_empty_line,
    line_html_align_dir,
    prefix_html_align_dir,
    strip_editor_bidi_marks,
    text_has_hebrew,
)
from app.utils.text_direction import exam_content_is_rtl
from fpdf import FPDF

FONT_FAMILY = "ExamSans"
FALLBACK_FAMILY = "ExamSymbols"
_OPTION_LABELS_HE = list("אבגדהוזחט")

COLOR_PRIMARY = (37, 99, 235)
COLOR_PRIMARY_DARK = (29, 78, 216)
COLOR_MUTED = (100, 116, 139)
COLOR_BORDER = (226, 232, 240)
COLOR_CORRECT_BG = (220, 252, 231)
COLOR_CORRECT_TEXT = (21, 128, 61)
COLOR_CORRECT_MARK = (22, 163, 74)

OPTION_ROW_H = 7.5
OPTION_INDENT = 6
QUESTION_IMAGE_MAX_H = 65
OPTION_IMAGE_MAX_H = 45
OPTION_MEASURE_ROOM = 100  # mm : en dessous, chaque réponse est mesurée pour ne pas la couper
TEXT_COLOR = (15, 23, 42)


@dataclass(frozen=True)
class Palette:
    """Couleurs du PDF ; en noir et blanc, pas de bandeau plein et des traits fins mais visibles."""

    band: tuple[int, int, int] | None
    accent: tuple[int, int, int]
    muted: tuple[int, int, int]
    border: tuple[int, int, int]
    correct_bg: tuple[int, int, int]
    correct_text: tuple[int, int, int]
    correct_mark: tuple[int, int, int]


PALETTE_COLOR = Palette(
    band=COLOR_PRIMARY,
    accent=COLOR_PRIMARY_DARK,
    muted=COLOR_MUTED,
    border=COLOR_BORDER,
    correct_bg=COLOR_CORRECT_BG,
    correct_text=COLOR_CORRECT_TEXT,
    correct_mark=COLOR_CORRECT_MARK,
)
PALETTE_BW = Palette(
    band=None,
    accent=TEXT_COLOR,
    muted=(71, 85, 105),
    border=(148, 163, 184),
    correct_bg=(226, 232, 240),
    correct_text=TEXT_COLOR,
    correct_mark=TEXT_COLOR,
)


@dataclass(frozen=True)
class PdfLayout:
    lang: str
    rtl: bool

    @property
    def align(self) -> str:
        return "R" if self.rtl else "L"

    @property
    def html_align(self) -> str:
        return "right" if self.rtl else "left"

    @property
    def html_dir(self) -> str:
        return "rtl" if self.rtl else "ltr"


def _layout_for_exam(exam: Exam, questions: list[Question]) -> PdfLayout:
    rtl = exam_content_is_rtl(questions)
    if rtl:
        lang = ExamQuestionsLanguage.HE
    else:
        raw = (exam.questions_language or ExamQuestionsLanguage.FR).lower()
        lang = raw if raw != ExamQuestionsLanguage.HE else ExamQuestionsLanguage.FR
    return PdfLayout(lang=lang, rtl=rtl)


def _question_type_label(question_type: QuestionType | str, lang: str) -> str:
    he = {
        QuestionType.SINGLE: "בחירה יחידה",
        QuestionType.MULTIPLE: "בחירה מרובה",
        QuestionType.OPEN: "שאלה פתוחה",
        "single": "בחירה יחידה",
        "multiple": "בחירה מרובה",
        "open": "שאלה פתוחה",
    }
    fr = {
        QuestionType.SINGLE: "Choix unique",
        QuestionType.MULTIPLE: "Choix multiple",
        QuestionType.OPEN: "Question ouverte",
        "single": "Choix unique",
        "multiple": "Choix multiple",
        "open": "Question ouverte",
    }
    en = {
        QuestionType.SINGLE: "Single choice",
        QuestionType.MULTIPLE: "Multiple choice",
        QuestionType.OPEN: "Open question",
        "single": "Single choice",
        "multiple": "Multiple choice",
        "open": "Open question",
    }
    ru = {
        QuestionType.SINGLE: "Один ответ",
        QuestionType.MULTIPLE: "Несколько ответов",
        QuestionType.OPEN: "Открытый вопрос",
        "single": "Один ответ",
        "multiple": "Несколько ответов",
        "open": "Открытый вопрос",
    }
    tables = {"he": he, "fr": fr, "en": en, "ru": ru}
    return tables.get(lang, en).get(question_type, "")


_COVER_LABELS = {
    "he": {
        "duration": "משך: {n} דקות",
        "questions": "שאלות: {n}",
        "points": "סה״כ נקודות: {n}",
        "class": "כיתה: {v}",
        "date": "תאריך: {v}",
        "teacher_name": "מורה: {v}",
        "teacher": "✓ מסמך למורה — תשובות נכונות מסומנות",
        "teacher_color": "✓ מסמך למורה — תשובות נכונות מסומנות בירוק",
        "name": "שם:",
        "id_number": "ת.ז.:",
        "class_name": "כיתה:",
        "instructions": "הוראות:",
        "allowed_material": "חומר עזר מותר:",
        "version": "גרסה {v}",
    },
    "fr": {
        "duration": "Durée : {n} min",
        "questions": "Questions : {n}",
        "points": "Total : {n} pts",
        "class": "Classe : {v}",
        "date": "Date : {v}",
        "teacher_name": "Enseignant : {v}",
        "teacher": "✓ Document enseignant — bonnes réponses marquées",
        "teacher_color": "✓ Document enseignant — bonnes réponses en vert",
        "name": "Nom :",
        "id_number": "N° :",
        "class_name": "Classe :",
        "instructions": "Consignes :",
        "allowed_material": "Matériel autorisé :",
        "version": "Version {v}",
    },
    "ru": {
        "duration": "Длительность: {n} мин",
        "questions": "Вопросов: {n}",
        "points": "Всего баллов: {n}",
        "class": "Класс: {v}",
        "date": "Дата: {v}",
        "teacher_name": "Преподаватель: {v}",
        "teacher": "✓ Для преподавателя — верные ответы отмечены",
        "teacher_color": "✓ Для преподавателя — верные ответы отмечены зелёным",
        "name": "ФИО:",
        "id_number": "ID:",
        "class_name": "Класс:",
        "instructions": "Инструкции:",
        "allowed_material": "Разрешённые материалы:",
        "version": "Вариант {v}",
    },
    "en": {
        "duration": "Duration: {n} min",
        "questions": "Questions: {n}",
        "points": "Total: {n} pts",
        "class": "Class: {v}",
        "date": "Date: {v}",
        "teacher_name": "Teacher: {v}",
        "teacher": "✓ Teacher copy — correct answers marked",
        "teacher_color": "✓ Teacher copy — correct answers highlighted in green",
        "name": "Name:",
        "id_number": "ID:",
        "class_name": "Class:",
        "instructions": "Instructions:",
        "allowed_material": "Allowed material:",
        "version": "Version {v}",
    },
}
_STUDENT_FIELD_KEYS = ("name", "id_number", "class_name")
_BLANK_BY_FIELD_COUNT = {1: 34, 2: 22, 3: 14}


def _cover_labels(layout: PdfLayout) -> dict[str, str]:
    return _COVER_LABELS.get(layout.lang, _COVER_LABELS["en"])


def _display_date(value: str) -> str:
    """Date saisie au format ISO (champ date du navigateur) : 2026-12-15 → 15.12.2026."""
    match = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value.strip())
    return f"{match[3]}.{match[2]}.{match[1]}" if match else value.strip()


def _cover_meta(header: PdfHeaderFields, labels: dict[str, str], q_count: int, total_pts: float) -> str:
    parts = [header.course_name.strip()]
    if header.class_name.strip():
        parts.append(labels["class"].format(v=header.class_name.strip()))
    if header.exam_date.strip():
        parts.append(labels["date"].format(v=_display_date(header.exam_date)))
    if header.duration_minutes:
        parts.append(labels["duration"].format(n=header.duration_minutes))
    parts.append(labels["questions"].format(n=q_count))
    if header.show_total_points:
        parts.append(labels["points"].format(n=f"{total_pts:g}"))
    return "  ·  ".join(p for p in parts if p)


def _student_line(fields: PdfStudentFields, labels: dict[str, str]) -> str:
    keys = [k for k in _STUDENT_FIELD_KEYS if getattr(fields, k)]
    if not keys:
        return ""
    blank = "_" * _BLANK_BY_FIELD_COUNT[len(keys)]
    return "     ".join(f"{labels[k]} {blank}" for k in keys)


def default_header(exam: Exam, course_name: str = "") -> PdfHeaderFields:
    """Entête d'un export sans réglage (ancienne route) : titre, cours, durée, nom et ת.ז."""
    return PdfHeaderFields(
        title=(exam.title or "").strip() or "—",
        course_name=course_name,
        duration_minutes=getattr(exam, "duration_minutes", None),
    )


def _points_meta(points: float, q_type: str, layout: PdfLayout) -> str:
    label = _question_type_label(q_type, layout.lang)
    if layout.lang == "he":
        return f"{points:g} נק' · {label}"
    if layout.lang == "fr":
        pt = "pt" if points == 1 else "pts"
        return f"{points:g} {pt} · {label}"
    if layout.lang == "ru":
        return f"{points:g} б. · {label}"
    pt = "pt" if points == 1 else "pts"
    return f"{points:g} {pt} · {label}"


def _option_label(index: int, layout: PdfLayout) -> str:
    if layout.rtl:
        if index < len(_OPTION_LABELS_HE):
            return _OPTION_LABELS_HE[index]
        return str(index + 1)
    return chr(ord("A") + index) if index < 26 else str(index + 1)


def _backend_root() -> Path:
    return Path(__file__).resolve().parent.parent.parent


def _font_candidates() -> list[Path]:
    root = _backend_root()
    return [
        root / "assets" / "fonts" / "DejaVuSans.ttf",
        root / "assets" / "fonts" / "SegoeUI.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("C:/Windows/Fonts/segoeui.ttf"),
    ]


def _bold_font_candidates(regular: Path) -> list[Path]:
    return [
        regular.parent / "SegoeUI-Bold.ttf",
        regular.parent / "DejaVuSans-Bold.ttf",
        Path("C:/Windows/Fonts/segoeuib.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]


def _resolve_font_path() -> Path:
    for path in _font_candidates():
        if path.is_file() and path.stat().st_size > 10_000:
            return path
    raise FileNotFoundError("Police Unicode introuvable pour le PDF")


def _resolve_bold_font_path(regular: Path) -> Path:
    for path in _bold_font_candidates(regular):
        if path.is_file() and path.stat().st_size > 10_000:
            return path
    return regular


def _pdf_download_filename(title: str | None, exam_id: int) -> str:
    base = (title or "").strip() or f"exam_{exam_id}"
    base = re.sub(r'[\r\n"/\\]', "", base)[:120]
    if not base.lower().endswith(".pdf"):
        base = f"{base}.pdf"
    return base


def _ascii_filename_fallback(title: str | None, exam_id: int) -> str:
    """Nom ASCII uniquement — en-tête HTTP latin-1 (Starlette)."""
    ascii_title = re.sub(r"[^A-Za-z0-9\s_-]", "", title or "").strip()
    ascii_title = re.sub(r"\s+", "_", ascii_title)[:60]
    base = ascii_title or f"exam_{exam_id}"
    return f"{base}.pdf"


def pdf_content_disposition(exam: Exam) -> str:
    display = _pdf_download_filename(exam.title, exam.id)
    encoded = quote(display, safe="")
    fallback = _ascii_filename_fallback(exam.title, exam.id)
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{encoded}'


def _page_footer_prefix(lang: str) -> str:
    return {"he": "עמוד", "fr": "Page", "en": "Page", "ru": "Стр."}.get(lang, "Page")


class _ExamPdf(FPDF):
    layout: PdfLayout = PdfLayout(lang="he", rtl=True)
    palette: Palette = PALETTE_COLOR
    # Vrai : « page x / y » et rappel d'entête sont posés à la fin (`_finish_pages`).
    numbered_at_end: bool = False

    def footer(self) -> None:
        if self.numbered_at_end:
            return
        prefix = _page_footer_prefix(self.layout.lang)
        self.set_y(-14)
        self.set_font(FONT_FAMILY, size=9)
        self.set_text_color(*COLOR_MUTED)
        self.cell(0, 8, f"{prefix} {self.page_no()}", align="C")


def _create_pdf(layout: PdfLayout, palette: Palette = PALETTE_COLOR) -> _ExamPdf:
    pdf = _ExamPdf()
    pdf.layout = layout
    pdf.palette = palette
    pdf.set_margins(18, 18, 18)
    pdf.set_auto_page_break(auto=True, margin=20)
    regular = _resolve_font_path()
    bold = _resolve_bold_font_path(regular)
    pdf.add_font(FONT_FAMILY, "", str(regular))
    pdf.add_font(FONT_FAMILY, "B", str(bold))
    # Symboles absents de la police principale (✓, ∈…) : police mathématique livrée avec ziamath.
    pdf.add_font(FALLBACK_FAMILY, "", str(pdf_math.MATH_FONT))
    pdf.set_fallback_fonts([FALLBACK_FAMILY])
    pdf.alias_nb_pages()
    try:
        pdf.set_text_shaping(True)
    except Exception:
        pass
    return pdf


def _rich(pdf: FPDF) -> RichText:
    """Un moteur de texte par PDF (le PDF de mesure a le sien)."""
    rich = getattr(pdf, "_rich_text", None)
    if rich is None:
        pdf_math.configure(_resolve_font_path())
        rich = RichText(pdf, FONT_FAMILY)
        pdf._rich_text = rich
    return rich


def _text_style(size: float, h: float, style: str, color: tuple[int, int, int]) -> TextStyle:
    return TextStyle(size=size, line_h=h, bold="B" in style, color=color)


def _text_box(pdf: FPDF, indent: float, right: bool) -> tuple[float, float]:
    """Abscisse et largeur ; le retrait se prend du côté où la ligne est calée.

    Garde la marge intérieure de `multi_cell` (c_margin des deux côtés), qui écartait le texte du cadre.
    """
    pad = pdf.c_margin
    width = pdf.epw - indent - 2 * pad
    return (pdf.l_margin + pad if right else pdf.l_margin + indent + pad), width


def _write_text(
    pdf: FPDF,
    text: str,
    layout: PdfLayout,
    *,
    size: int = 11,
    h: float = 7,
    style: str = "",
    color: tuple[int, int, int] = (15, 23, 42),
    indent: float = 0,
    html_align: str | None = None,
    html_dir: str | None = None,
) -> None:
    align = html_align or layout.html_align
    rtl = (html_dir or layout.html_dir) == "rtl"
    x, width = _text_box(pdf, indent, align == "right")
    _rich(pdf).paragraph(
        strip_editor_bidi_marks(text or ""),
        x=x,
        width=width,
        align={"right": "R", "center": "C"}.get(align, "L"),
        rtl=rtl,
        style=_text_style(size, h, style, color),
    )


def _split_display_lines(text: str) -> list[str]:
    return strip_editor_bidi_marks(text or "").split("\n")


def _write_content_line(
    pdf: FPDF,
    line: str,
    layout: PdfLayout,
    *,
    html_align: str,
    html_dir: str,
    size: int = 11,
    h: float = 7,
    style: str = "",
    color: tuple[int, int, int] = (15, 23, 42),
    indent: float = 0,
) -> None:
    _write_text(
        pdf,
        line,
        layout,
        size=size,
        h=h,
        style=style,
        color=color,
        indent=indent,
        html_align=html_align,
        html_dir=html_dir,
    )


def _write_multiline_content(
    pdf: FPDF,
    text: str,
    layout: PdfLayout,
    *,
    question_rtl: bool,
    question_text: str | None = None,
    size: int = 11,
    h: float = 7,
    style: str = "",
    color: tuple[int, int, int] = (15, 23, 42),
    indent: float = 0,
) -> None:
    """Lignes de texte (sens propre à chaque ligne), formules centrées et tableaux."""
    rich = _rich(pdf)
    text_style = _text_style(size, h, style, color)
    for block in split_blocks(strip_editor_bidi_marks(text or "")):
        if block.kind == "line":
            html_align, html_dir = line_html_align_dir(
                block.text, default_rtl=question_rtl, question_text=question_text
            )
            _write_content_line(
                pdf,
                block.text,
                layout,
                html_align=html_align,
                html_dir=html_dir,
                size=size,
                h=h,
                style=style,
                color=color,
                indent=indent,
            )
            continue
        x, width = _text_box(pdf, indent, question_rtl)
        if block.kind == "display":
            rich.display(block.text, x=x, width=width, style=text_style)
        elif block.kind == "code":
            rich.code(block.text, x=x, width=width, style=text_style)
        else:
            rich.table(block.rows, x=x, width=width, rtl=question_rtl, style=text_style)


def _write_index_line(
    pdf: FPDF,
    index: int,
    question_text: str,
    layout: PdfLayout,
    *,
    question_rtl: bool,
) -> None:
    lines = _split_display_lines(question_text)
    anchor = first_non_empty_line(lines)
    html_align, html_dir = line_html_align_dir(anchor, default_rtl=question_rtl)
    _write_content_line(
        pdf,
        f"{index}.",
        layout,
        html_align=html_align,
        html_dir=html_dir,
        size=11,
        h=7,
        style="B",
        color=(15, 23, 42),
    )


def _draw_header_band(pdf: FPDF) -> None:
    pdf.set_fill_color(*COLOR_PRIMARY)
    pdf.rect(0, 0, pdf.w, 28, style="F")


LOGO_MAX_H = 16
LOGO_MAX_W = 45
TITLE_BAND_H = 15


def _logo_size(path: Path) -> tuple[float, float] | None:
    """Largeur et hauteur du logo (mm), proportions gardées ; None si l'image est illisible."""
    try:
        from PIL import Image

        with Image.open(path) as img:
            px_w, px_h = img.size
    except Exception:
        return None
    if not px_w or not px_h:
        return None
    h = LOGO_MAX_H
    w = h * px_w / px_h
    if w > LOGO_MAX_W:
        w, h = LOGO_MAX_W, LOGO_MAX_W * px_h / px_w
    return w, h


def _write_institution_row(pdf: FPDF, layout: PdfLayout, header: PdfHeaderFields, logo: Path | None) -> None:
    """Logo du côté où commence la ligne, nom de l'établissement à côté."""
    name = header.institution_name.strip()
    size = _logo_size(logo) if logo and header.show_logo else None
    if not name and not size:
        return
    top = pdf.get_y()
    indent = 0.0
    if size:
        w, h = size
        x = pdf.w - pdf.r_margin - w if layout.rtl else pdf.l_margin
        pdf.image(open_image_for_pdf(logo), x=x, y=top, w=w, h=h)
        indent = w + 4
    if name:
        text_h = 7
        logo_h = size[1] if size else text_h
        pdf.set_y(top + max(0.0, (logo_h - text_h) / 2))
        _write_text(pdf, name, layout, size=12, h=text_h, style="B", color=TEXT_COLOR, indent=indent)
    pdf.set_y(top + max(size[1] if size else 0.0, pdf.get_y() - top) + 3)


def _write_title(pdf: FPDF, layout: PdfLayout, title: str) -> None:
    palette = pdf.palette
    if palette.band is None:
        _write_text(pdf, title, layout, size=18, h=10, style="B", color=TEXT_COLOR, html_align="center")
        pdf.ln(1)
        return
    top = pdf.get_y()
    height = _probe_for(pdf).height(
        lambda p: _write_text(p, title, layout, size=18, h=10, style="B", html_align="center"), pdf.w
    )
    band_h = max(TITLE_BAND_H, height + 5)
    pdf.set_fill_color(*palette.band)
    pdf.rect(0, top, pdf.w, band_h, style="F")
    pdf.set_y(top + (band_h - height) / 2)
    _write_text(pdf, title, layout, size=18, h=10, style="B", color=(255, 255, 255), html_align="center")
    pdf.set_y(top + band_h + 3)


def _write_boxed_notes(pdf: FPDF, layout: PdfLayout, header: PdfHeaderFields, labels: dict[str, str]) -> None:
    """Consignes et matériel autorisé dans un cadre fin."""
    notes = [
        (labels["instructions"], header.instructions.strip()),
        (labels["allowed_material"], header.allowed_material.strip()),
    ]
    notes = [(label, text) for label, text in notes if text]
    if not notes:
        return
    pdf.ln(2)
    start = (pdf.page, pdf.get_y() + 1)
    pdf.ln(2)
    for label, text in notes:
        _write_text(pdf, label, layout, size=10, h=6, style="B", color=TEXT_COLOR, indent=3)
        _write_lines(pdf, text, layout, size=10, h=6, color=TEXT_COLOR, indent=3)
        pdf.ln(1)
    _draw_question_border(pdf, start, (pdf.page, pdf.get_y()))
    pdf.ln(3)


def _write_cover(
    pdf: FPDF,
    exam: Exam,
    layout: PdfLayout,
    header: PdfHeaderFields,
    question_count: int,
    total_points: float,
    *,
    include_answers: bool,
    logo: Path | None = None,
    version_label: str | None = None,
) -> None:
    labels = _cover_labels(layout)
    palette = pdf.palette
    pdf.add_page()
    pdf.set_y(12)
    _write_institution_row(pdf, layout, header, logo)
    _write_title(pdf, layout, header.title)
    if version_label:
        version = labels["version"].format(v=version_label)
        _write_text(pdf, version, layout, size=13, h=8, style="B", color=TEXT_COLOR, html_align="center")
    meta = _cover_meta(header, labels, question_count, total_points)
    _write_text(pdf, meta, layout, size=10, h=6, color=palette.muted, html_align="center")
    if header.teacher_name.strip():
        teacher = labels["teacher_name"].format(v=header.teacher_name.strip())
        _write_text(pdf, teacher, layout, size=10, h=6, color=palette.muted, html_align="center")
    if exam.description:
        pdf.ln(2)
        _write_lines(pdf, exam.description, layout, size=10, h=6, color=TEXT_COLOR)
    if include_answers:
        pdf.ln(2)
        note = labels["teacher_color"] if palette.band else labels["teacher"]
        _write_text(pdf, note, layout, size=9, h=5, color=palette.correct_mark)
    else:
        line = _student_line(header.student_fields, labels)
        if line:
            pdf.ln(4)
            _write_text(pdf, line, layout, size=11, h=8, color=TEXT_COLOR)
    _write_boxed_notes(pdf, layout, header, labels)
    pdf.ln(3)
    pdf.set_draw_color(*palette.border)
    pdf.set_line_width(0.3)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(6)


RUNNING_HEADER_Y = 8


def _finish_pages(pdf: FPDF, layout: PdfLayout, title: str, version_label: str | None = None) -> None:
    """Rappel d'entête (pages 2 et suivantes) et « page x / y », posés une fois le nombre de pages connu."""
    total = pdf.page
    current = pdf.page
    auto, margin = pdf.auto_page_break, pdf.b_margin
    pdf.set_auto_page_break(auto=False)
    prefix = _page_footer_prefix(layout.lang)
    version = _cover_labels(layout)["version"].format(v=version_label) if version_label else ""
    running = f"{title}  ·  {version}" if version else title
    for page in range(1, total + 1):
        pdf.page = page
        if page > 1:
            pdf.set_y(RUNNING_HEADER_Y)
            _write_text(pdf, running, layout, size=8, h=5, color=pdf.palette.muted)
            pdf.set_draw_color(*pdf.palette.border)
            pdf.set_line_width(0.2)
            y = pdf.get_y() + 0.5
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
        pdf.set_y(pdf.h - 14)
        footer = f"{prefix} {page} / {total}" + (f"  ·  {version}" if version else "")
        _write_text(pdf, footer, layout, size=9, h=8, color=pdf.palette.muted, html_align="center")
    pdf.page = current
    pdf.set_auto_page_break(auto=auto, margin=margin)


PROBE_PAGE_H = 3000
BORDER_TOP = 1
BORDER_BOTTOM = 2
TALL_BLOCK_MIN_ROOM = 0.4  # part de page libre en dessous de laquelle un bloc trop haut commence page suivante


class _HeightProbe:
    """Mesure la hauteur d'un bloc en l'écrivant sur une page très haute d'un PDF jetable."""

    def __init__(self, layout: PdfLayout) -> None:
        self.pdf = _create_pdf(layout)
        self.pdf.set_auto_page_break(auto=False)

    def height(self, write: Callable[[FPDF], None], width: float) -> float:
        self.pdf.add_page(format=(width, PROBE_PAGE_H))
        top = self.pdf.t_margin
        self.pdf.set_y(top)
        write(self.pdf)
        return self.pdf.get_y() - top


def _probe_for(pdf: FPDF) -> _HeightProbe:
    """PDF de mesure attaché au PDF en cours (créé au premier besoin)."""
    probe = getattr(pdf, "_height_probe", None)
    if probe is None:
        probe = _HeightProbe(pdf.layout)
        pdf._height_probe = probe
    return probe


def _keep_together(pdf: FPDF, height: float) -> None:
    """Passe à la page suivante si le bloc ne tient pas ici mais tiendrait sur une page vide.

    Un bloc plus haut qu'une page reste coupé ; il commence quand même sur une page neuve
    s'il ne reste qu'un bas de page (sinon seul son titre resterait en bas).
    """
    at_top = pdf.get_y() <= pdf.t_margin + 0.5
    page_h = pdf.page_break_trigger - pdf.t_margin
    remaining = pdf.page_break_trigger - pdf.get_y()
    if at_top or height <= remaining:
        return
    if height <= page_h or remaining < TALL_BLOCK_MIN_ROOM * page_h:
        pdf.add_page()


def _draw_question_border(
    pdf: FPDF, start: tuple[int, float], end: tuple[int, float]
) -> None:
    """Cadre de la question ; une question coupée reçoit un cadre par page."""
    (first_page, y0), (last_page, y1) = start, end
    current = pdf.page
    pdf.set_draw_color(*pdf.palette.border)
    pdf.set_line_width(0.3)
    for page in range(first_page, last_page + 1):
        pdf.page = page
        top = y0 - BORDER_TOP if page == first_page else pdf.t_margin - BORDER_TOP
        bottom = y1 + BORDER_BOTTOM if page == last_page else pdf.page_break_trigger
        pdf.rect(pdf.l_margin, top, pdf.epw, bottom - top, style="D")
    pdf.page = current


def _write_embedded_image(
    pdf: FPDF,
    image_url: str | None,
    *,
    indent: float = 0,
    max_height: float = QUESTION_IMAGE_MAX_H,
) -> None:
    path = local_path_from_image_url(image_url)
    if not path:
        return
    source = open_image_for_pdf(path)
    max_w = pdf.epw - indent
    pdf.ln(1)
    pdf.image(
        source,
        x=pdf.l_margin + indent,
        w=max_w,
        h=max_height,
        keep_aspect_ratio=True,
    )
    pdf.ln(2)


def _write_option_line(
    pdf: FPDF,
    layout: PdfLayout,
    label: str,
    text: str,
    image_url: str | None,
    is_correct: bool,
    *,
    include_answers: bool,
    question_rtl: bool,
    question_text: str,
) -> None:
    show_correct = include_answers and is_correct

    def body(target: FPDF) -> None:
        _write_option_body(
            target, layout, label, text, image_url, show_correct,
            question_rtl=question_rtl, question_text=question_text,
        )

    # Le PDF de mesure (sans saut de page automatique) écrit seulement le contenu.
    near_bottom = pdf.page_break_trigger - pdf.get_y() < OPTION_MEASURE_ROOM
    if not pdf.auto_page_break or not (show_correct or near_bottom):
        body(pdf)
        return
    # Réponse gardée entière (lettre comprise) ; bonne réponse : fond vert à la hauteur réelle.
    height = _probe_for(pdf).height(body, pdf.w)
    _keep_together(pdf, height)
    if show_correct:
        top = pdf.get_y()
        pdf.set_fill_color(*pdf.palette.correct_bg)
        pdf.rect(pdf.l_margin, top, pdf.epw, min(height, pdf.page_break_trigger - top), style="F")
    body(pdf)


def _write_option_body(
    pdf: FPDF,
    layout: PdfLayout,
    label: str,
    text: str,
    image_url: str | None,
    show_correct: bool,
    *,
    question_rtl: bool,
    question_text: str,
) -> None:
    lines = _split_display_lines(text)
    mark = " ✓" if show_correct else ""
    color = pdf.palette.correct_text if show_correct else (51, 65, 85)
    anchor = first_non_empty_line(lines)
    html_align, html_dir = prefix_html_align_dir(anchor, question_rtl=question_rtl)
    _write_content_line(
        pdf,
        f"{label}.{mark}",
        layout,
        html_align=html_align,
        html_dir=html_dir,
        size=10,
        h=OPTION_ROW_H,
        color=color,
        indent=OPTION_INDENT,
    )
    if text.strip():
        _write_multiline_content(
            pdf,
            text,
            layout,
            question_rtl=question_rtl,
            question_text=question_text,
            size=10,
            h=OPTION_ROW_H,
            color=color,
            indent=OPTION_INDENT,
        )
    _write_embedded_image(
        pdf,
        image_url,
        indent=OPTION_INDENT + 2,
        max_height=OPTION_IMAGE_MAX_H,
    )


def _write_lines(pdf: FPDF, text: str, layout: PdfLayout, **style) -> None:
    """Texte de consigne sur plusieurs lignes : une ligne du PDF par ligne saisie."""
    for line in text.splitlines():
        if line.strip():
            _write_text(pdf, line.strip(), layout, **style)


def _section_rule_text(section: ExamSection, count: int, layout: PdfLayout) -> str:
    required = section.required_count
    if not required or required >= count:
        return ""
    if layout.lang == "he":
        return f"יש לענות על {required} מתוך {count} שאלות."
    if layout.lang == "fr":
        return f"Répondre à {required} questions sur {count}."
    if layout.lang == "ru":
        return f"Ответьте на {required} из {count} вопросов."
    return f"Answer {required} of {count} questions."


def _write_section_header(pdf: FPDF, layout: PdfLayout, section: ExamSection, count: int) -> None:
    pdf.ln(4)
    _write_text(pdf, section.title, layout, size=14, h=9, style="B", color=pdf.palette.accent)
    if section.instructions:
        _write_lines(pdf, section.instructions, layout, size=10, h=6, color=(15, 23, 42))
    rule = _section_rule_text(section, count, layout)
    if rule:
        _write_text(pdf, rule, layout, size=10, h=6, style="B", color=(15, 23, 42))


@dataclass(frozen=True)
class _PaperQuestion:
    """Question telle qu'imprimée dans une version : options dans l'ordre tiré."""

    question: Question
    options: list

    def __getattr__(self, name: str):
        return getattr(self.question, name)


def _question_options(question) -> list:
    if isinstance(question, _PaperQuestion):
        return question.options
    return sorted(question.options, key=lambda o: o.order_index)


def _paper_questions(
    questions: list[Question],
    question_order: list[int] | None,
    option_orders: dict[str, list[int]] | None,
) -> list:
    """Questions dans l'ordre de la version ; une question ou option ajoutée depuis le tirage va à la fin."""
    if question_order is None:
        return sorted(questions, key=lambda q: (q.order_index, q.id))
    by_id = {q.id: q for q in questions}
    rank = {qid: i for i, qid in enumerate(question_order)}
    ordered = sorted(questions, key=lambda q: (rank.get(q.id, len(rank)), q.order_index, q.id))
    result = []
    for question in ordered:
        order = (option_orders or {}).get(str(question.id))
        if order is None:
            result.append(question)
            continue
        option_rank = {oid: i for i, oid in enumerate(order)}
        options = sorted(question.options, key=lambda o: (option_rank.get(o.id, len(option_rank)), o.order_index, o.id))
        result.append(_PaperQuestion(by_id[question.id], options))
    return result


def _write_question_answers(
    pdf: FPDF,
    layout: PdfLayout,
    question: Question,
    include_answers: bool,
    question_rtl: bool,
    q_text: str,
) -> None:
    for i, opt in enumerate(_question_options(question)):
        _write_option_line(
            pdf,
            layout,
            _option_label(i, layout),
            opt.text,
            opt.image_url,
            bool(opt.is_correct),
            include_answers=include_answers,
            question_rtl=question_rtl,
            question_text=q_text,
        )
    model = (question.model_answer or "").strip()
    if not include_answers or not model:
        return
    label = "תשובה לדוגמה:" if layout.lang == "he" else "Model answer:"
    _write_text(pdf, label, layout, size=9, h=5, color=pdf.palette.muted)
    _write_multiline_content(
        pdf,
        model,
        layout,
        question_rtl=question_rtl,
        question_text=q_text,
        size=10,
        h=6,
        color=(15, 23, 42),
        indent=OPTION_INDENT,
    )


def _question_is_rtl(q_text: str, layout: PdfLayout) -> bool:
    """Sens de la question : dans un examen en hébreu, une question qui contient de l'hébreu
    reste de droite à gauche même si du code (lettres latines) y domine ; sinon les réponses
    changeraient de côté d'une question à l'autre."""
    if content_dir_for_question_text(q_text) == "rtl":
        return True
    return layout.rtl and text_has_hebrew(q_text)


def _write_question_body(
    pdf: FPDF,
    layout: PdfLayout,
    index: int,
    question: Question,
    *,
    include_answers: bool,
) -> None:
    q_text = question.text or ""
    question_rtl = _question_is_rtl(q_text, layout)
    q_align = "right" if question_rtl else "left"
    q_dir = "rtl" if question_rtl else "ltr"
    _write_text(
        pdf,
        _points_meta(question.points, question.question_type, layout),
        layout,
        size=9,
        h=5,
        color=pdf.palette.muted,
        html_align=q_align,
        html_dir=q_dir,
    )
    pdf.ln(1)
    _write_index_line(pdf, index, q_text, layout, question_rtl=question_rtl)
    if q_text.strip():
        _write_multiline_content(
            pdf,
            q_text,
            layout,
            question_rtl=question_rtl,
            size=11,
            h=7,
            color=(15, 23, 42),
        )
    _write_embedded_image(pdf, question.image_url)
    pdf.ln(1)
    _write_question_answers(pdf, layout, question, include_answers, question_rtl, q_text)


def _question_height(
    probe: _HeightProbe,
    pdf: FPDF,
    layout: PdfLayout,
    index: int,
    question: Question,
    *,
    include_answers: bool,
) -> float:
    body = probe.height(
        lambda p: _write_question_body(p, layout, index, question, include_answers=include_answers),
        pdf.w,
    )
    return body + BORDER_TOP + BORDER_BOTTOM


def _write_question(
    pdf: FPDF,
    layout: PdfLayout,
    index: int,
    question: Question,
    *,
    include_answers: bool,
    probe: _HeightProbe,
) -> None:
    pdf.ln(3)
    height = _question_height(probe, pdf, layout, index, question, include_answers=include_answers)
    _keep_together(pdf, height)
    start = (pdf.page, pdf.get_y())
    _write_question_body(pdf, layout, index, question, include_answers=include_answers)
    end = (pdf.page, pdf.get_y())
    _draw_question_border(pdf, start, end)
    pdf.set_y(end[1] + 4)


def build_exam_pdf_bytes(
    exam: Exam,
    questions: list[Question],
    course_name: str = "",
    *,
    include_answers: bool = False,
    sections: list[ExamSection] | None = None,
    header: PdfHeaderFields | None = None,
    color: bool = True,
    logo: Path | None = None,
    question_order: list[int] | None = None,
    option_orders: dict[str, list[int]] | None = None,
    version_label: str | None = None,
) -> bytes:
    """`header` absent : titre, cours, durée et lignes nom / ת.ז. (ancien export).

    `question_order` / `option_orders` : ordre d'une version tirée ; `version_label` l'imprime.
    """
    layout = _layout_for_exam(exam, questions)
    ordered = _paper_questions(questions, question_order, option_orders)
    parts = sections or []
    by_section = {s.id: s for s in parts}
    total_points = exam_max_score({q.id: q for q in ordered}, scoring_rules(exam, parts))
    header = header or default_header(exam, course_name)
    pdf = _create_pdf(layout, PALETTE_COLOR if color else PALETTE_BW)
    pdf.numbered_at_end = True
    _write_cover(
        pdf, exam, layout, header, len(ordered), total_points,
        include_answers=include_answers, logo=logo, version_label=version_label,
    )
    probe = _probe_for(pdf)
    index = 0
    for group in group_questions_by_section(ordered, parts):
        section = by_section.get(group[0].section_id)
        if section:
            count = len(group)
            header_h = probe.height(
                lambda p, s=section, n=count: _write_section_header(p, layout, s, n), pdf.w
            )
            first_h = _question_height(
                probe, pdf, layout, index + 1, group[0], include_answers=include_answers
            )
            _keep_together(pdf, header_h + 3 + first_h)
            _write_section_header(pdf, layout, section, count)
        for question in group:
            index += 1
            _write_question(
                pdf, layout, index, question, include_answers=include_answers, probe=probe
            )
    _finish_pages(pdf, layout, header.title, version_label)
    out = BytesIO()
    pdf.output(out)
    return out.getvalue()


def pdf_filename_for_exam(exam: Exam) -> str:
    return _pdf_download_filename(exam.title, exam.id)
