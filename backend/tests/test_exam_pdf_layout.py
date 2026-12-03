"""Export PDF d'examen : questions non coupées entre deux pages, sens de lecture avec formules."""

from io import BytesIO
from types import SimpleNamespace

from app.services.exam_pdf import build_exam_pdf_bytes
from app.utils.text_direction import exam_content_is_rtl, text_looks_hebrew
from pypdf import PdfReader


def _option(oid: int, text: str, correct: bool = False):
    return SimpleNamespace(id=oid, order_index=oid, text=text, image_url=None, is_correct=correct)


def _question(qid: int, text: str, options=(), question_type: str = "single"):
    return SimpleNamespace(
        id=qid,
        order_index=qid,
        text=text,
        options=list(options),
        question_type=question_type,
        points=5,
        image_url=None,
        model_answer=None,
        section_id=None,
    )


def _exam():
    return SimpleNamespace(
        id=1,
        title="Examen de test",
        description="",
        duration_minutes=60,
        questions_language="fr",
        score_cap=None,
    )


def _pages_text(data: bytes) -> list[str]:
    return [page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages]


def _french_question(k: int, lines: int = 3):
    body = "\n".join(f"Ligne {n} de l'enonce Q{k}START" if n == 0 else f"Ligne {n} de l'enonce" for n in range(lines))
    options = [_option(10 * k + j, f"Reponse {j}") for j in range(3)] + [_option(10 * k + 9, f"Q{k}END")]
    return _question(k, body, options)


def test_question_starts_and_ends_on_the_same_page():
    questions = [_french_question(k, lines=3 + (k % 4)) for k in range(1, 16)]
    pages = _pages_text(build_exam_pdf_bytes(_exam(), questions))
    assert len(pages) > 2
    for k in range(1, 16):
        start = next(i for i, text in enumerate(pages) if f"Q{k}START" in text)
        end = next(i for i, text in enumerate(pages) if f"Q{k}END" in text)
        assert start == end, f"question {k} coupée entre les pages {start + 1} et {end + 1}"


def test_question_taller_than_a_page_is_still_printed_whole():
    questions = [_french_question(1), _french_question(2, lines=80), _french_question(3)]
    pages = _pages_text(build_exam_pdf_bytes(_exam(), questions))
    text = "\n".join(pages)
    assert "Ligne 79 de l'enonce" in text
    first = next(i for i, page in enumerate(pages) if "Q1END" in page)
    tall = next(i for i, page in enumerate(pages) if "Q2START" in page)
    assert tall == first, "une question plus haute qu'une page ne doit pas laisser une page vide"


def test_latex_commands_do_not_count_as_latin_letters():
    formula = "חשבו את הגבול:\n$$\n\\lim_{x\\to 0} \\frac{\\sin x}{x}\n$$"
    assert text_looks_hebrew(formula)
    assert exam_content_is_rtl([_question(1, formula, [_option(1, "$1$"), _option(2, "$0$")])])
    assert not text_looks_hebrew("Calculer $\\sqrt{x}$ pour x = 4")
    assert not text_looks_hebrew("Le prix est 5$ et 6$ en tout")
