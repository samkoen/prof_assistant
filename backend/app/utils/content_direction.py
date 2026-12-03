"""Direction RTL/LTR par ligne — aligné sur le frontend (examQuestionsLanguage)."""

from __future__ import annotations

import re

_BIDI_MARKS = re.compile(r"[\u200E\u200F]")
_HEBREW_RE = re.compile(r"[\u0590-\u05FF]")
_LATIN_RE = re.compile(r"[A-Za-zÀ-ÿĀ-žА-я]")
_MATH_NEUTRAL = "+-*/=^_{}().,[]"
# Début Markdown (puce, numéro, titre, citation, gras) : affiché autrement, il ne donne pas le sens.
_MARKDOWN_LEAD = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)])\s+|#{1,6}\s+|>\s*)?(?:\*\*|__)?")
_DIGITS_ONLY = re.compile(r"^[\d\u0660-\u0669\s]+$")
# Même règle que MATH_RE dans frontend/src/utils/latexMarkup.ts.
_LATEX_MATH = re.compile(
    r"\$\$[\s\S]+?\$\$|(?<![\\$])\$(?=[^\s$])[^$\n]*?[^\s$\\]\$(?![\d$])"
)


def strip_latex_math(text: str) -> str:
    """Retire les formules `$…$` / `$$…$$` : leurs commandes (\\frac, \\sin) ne sont pas du texte latin."""
    return _LATEX_MATH.sub(" ", text or "")


def strip_editor_bidi_marks(text: str) -> str:
    return _BIDI_MARKS.sub("", text or "")


def first_non_empty_line(lines: list[str]) -> str:
    for line in lines:
        if line.strip():
            return line
    return lines[0] if lines else ""


def text_is_digits_only(text: str) -> bool:
    body = strip_editor_bidi_marks(text).strip()
    if not body:
        return False
    return bool(_DIGITS_ONLY.match(body))


def _text_looks_hebrew(text: str) -> bool:
    prose = strip_latex_math(text)
    hebrew = len(_HEBREW_RE.findall(prose))
    latin = len(_LATIN_RE.findall(prose))
    if hebrew == 0:
        return False
    if latin == 0:
        return True
    return hebrew >= latin


def text_has_hebrew(text: str) -> bool:
    return bool(_HEBREW_RE.search(strip_latex_math(text)))


def content_dir_for_question_text(text: str) -> str:
    return "rtl" if _text_looks_hebrew(strip_editor_bidi_marks(text)) else "ltr"


def content_dir_for_option_text(option_text: str, question_text: str) -> str:
    q = strip_editor_bidi_marks(question_text)
    o = strip_editor_bidi_marks(option_text)
    if _text_looks_hebrew(q) and text_is_digits_only(o):
        return "rtl"
    return content_dir_for_question_text(o)


def content_dir_for_line(line: str, question_text: str | None = None) -> str:
    body = strip_editor_bidi_marks(line)
    if question_text and _text_looks_hebrew(question_text) and text_is_digits_only(body):
        return "rtl"
    for ch in _MARKDOWN_LEAD.sub("", body, count=1):
        if _HEBREW_RE.match(ch):
            return "rtl"
        if _LATIN_RE.match(ch) or ch.isdigit() or ch in _MATH_NEUTRAL:
            return "ltr"
    return "rtl"


def _only_formulas(line: str) -> bool:
    """Ligne faite de formules `$…$` sans lettre autour : elle suit le sens de la question."""
    if not _LATEX_MATH.search(line):
        return False
    prose = strip_latex_math(line)
    return not (_HEBREW_RE.search(prose) or _LATIN_RE.search(prose))


def line_html_align_dir(
    line: str, *, default_rtl: bool, question_text: str | None = None
) -> tuple[str, str]:
    body = strip_editor_bidi_marks(line)
    if text_is_digits_only(body):
        # Une sortie « 4 11 » se lit de gauche à droite, même calée à droite.
        return ("right" if default_rtl else "left"), "ltr"
    if not body.strip() or _only_formulas(body):
        if default_rtl:
            return "right", "rtl"
        return "left", "ltr"
    if content_dir_for_line(line, question_text) == "rtl":
        return "right", "rtl"
    return "left", "ltr"


def prefix_html_align_dir(anchor_line: str, *, question_rtl: bool) -> tuple[str, str]:
    if question_rtl:
        return "right", "rtl"
    return line_html_align_dir(anchor_line, default_rtl=False)
