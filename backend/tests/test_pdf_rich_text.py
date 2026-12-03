"""Texte riche du PDF : blocs, ordre bidi, coupure des lignes, formules."""

from io import BytesIO
from types import SimpleNamespace

import pytest
import ziamath as zm
from app.services import exam_pdf, pdf_math
from app.services.pdf_rich_text import RichText, TextStyle, _visual_order, split_blocks
from fpdf import FPDF
from pypdf import PdfReader


@pytest.fixture
def rich():
    pdf = exam_pdf._create_pdf(exam_pdf.PdfLayout(lang="he", rtl=True))
    pdf.add_page()
    return exam_pdf._rich(pdf)


def _visual_text(rich: RichText, text: str, *, rtl: bool) -> str:
    (line,) = rich.layout(text, 500, rtl=rtl, style=TextStyle())
    return "".join(line.atoms[k].char for k in _visual_order(line.levels))


def test_split_blocks_finds_display_math_and_tables():
    text = "Intro\n$$\n\\frac{a}{b}\n$$\n$$x^2$$\n| x | y |\n|---|---|\n| 1 | 2 |\nFin"
    blocks = split_blocks(text)
    assert [b.kind for b in blocks] == ["line", "display", "display", "table", "line"]
    assert blocks[1].text == "\\frac{a}{b}"
    assert blocks[2].text == "x^2"
    assert blocks[3].rows == [["x", "y"], ["1", "2"]]


def test_split_blocks_finds_code_fences_like_the_screen():
    text = "מה מדפיסה התוכנית?\n```\nfor i in range(3):\n    print(i)\n```\nבחרו."
    blocks = split_blocks(text)
    assert [b.kind for b in blocks] == ["line", "code", "line"]
    assert blocks[1].text == "for i in range(3):\n    print(i)"


def test_split_blocks_detects_ascii_trees_like_the_screen():
    blocks = split_blocks("העץ:\n  8\n / \\\n3\nסוף")
    assert [b.kind for b in blocks] == ["line", "code", "line"]
    assert blocks[1].text == "  8\n / \\\n3"


def test_ascii_tree_with_several_nodes_per_line_stays_whole():
    tree = "    30\n   /  \\\n  20    40\n /\n10"
    blocks = split_blocks(f"Soit l'arbre :\n{tree}\nQue se passe-t-il ?")
    assert [(b.kind, b.text) for b in blocks] == [
        ("line", "Soit l'arbre :"),
        ("code", tree),
        ("line", "Que se passe-t-il ?"),
    ]
    assert all(b.kind == "line" for b in split_blocks("Réponse :\n1 3 6 8 10"))


def test_fallback_glyph_does_not_leave_the_symbol_font_active(rich):
    pdf = rich.pdf
    rich.paragraph("א. ✓", x=20, width=170, align="R", rtl=True, style=TextStyle())
    assert pdf.current_font is pdf.fonts[pdf.font_family + pdf.font_style]


def test_inline_code_drops_backticks_and_uses_courier(rich):
    (line,) = rich.layout("relation `h = O(n!)` ici", 500, rtl=False, style=TextStyle())
    text = "".join(a.char for a in line.atoms)
    assert text == "relation h = O(n!) ici"
    assert [a.mono for a in line.atoms if a.char == "O"] == [True]
    rich.paragraph("relation `h = O(n!)` ici", x=20, width=170, align="L", rtl=False, style=TextStyle())


def test_code_block_wraps_long_lines(rich):
    lines = rich._code_lines("x = " + "1" * 300, 80, TextStyle())
    assert len(lines) > 1
    assert "".join(line for line, _ in lines) == "x = " + "1" * 300


def test_inline_dollars_stay_in_the_line():
    assert [b.kind for b in split_blocks("Prix 5$ et $x$ ici")] == ["line"]


def test_visual_order_reverses_rtl_runs_and_keeps_ltr_islands():
    assert _visual_order([0, 0, 1, 1, 1]) == [0, 1, 4, 3, 2]
    assert _visual_order([1, 1, 2, 2, 1]) == [4, 2, 3, 1, 0]


def test_hebrew_line_keeps_numbers_and_latin_in_reading_order(rich):
    visual = _visual_text(rich, "מה הערך של n=3 כאן", rtl=True)
    assert "n=3" in visual
    assert visual.endswith("המ")  # le premier mot hébreu est à droite


def test_latin_line_keeps_hebrew_word_readable(rich):
    visual = _visual_text(rich, "Le mot שלום ici", rtl=False)
    assert visual == "Le mot םולש ici"


def test_long_text_wraps_within_width(rich):
    lines = rich.layout("mot " * 80, 60, rtl=False, style=TextStyle())
    assert len(lines) > 3
    assert all(line.width <= 60.01 for line in lines)


def test_formula_is_one_atom_and_raises_the_line(rich):
    (plain,) = rich.layout("x", 500, rtl=False, style=TextStyle())
    (line,) = rich.layout("Soit $\\int_0^1 x\\,dx$ ici", 500, rtl=False, style=TextStyle())
    assert sum(1 for a in line.atoms if a.formula is not None) == 1
    assert line.height > plain.height


def test_invalid_formula_is_printed_as_text(rich):
    (line,) = rich.layout("Voir $\\frac{1}{$ ici", 500, rtl=False, style=TextStyle())
    assert all(a.formula is None for a in line.atoms)
    assert "$" in "".join(a.char for a in line.atoms)


def test_hebrew_inside_text_command_uses_the_pdf_font():
    pdf_math.configure(exam_pdf._resolve_font_path())
    font = zm.Latex("x").font
    glyph = font.findglyph("א", zm.styles.MathVariant())
    assert glyph.index != 0
    assert glyph.font is not font
    assert pdf_math._visual_text("\\text{אם} n") == "\\text{םא} n"


def _question(qid, text, options=()):
    return SimpleNamespace(
        id=qid, order_index=qid, text=text, options=list(options), question_type="single",
        points=5, image_url=None, model_answer=None, section_id=None,
    )


def _option(oid, text):
    return SimpleNamespace(id=oid, order_index=oid, text=text, image_url=None, is_correct=False)


def test_exam_pdf_draws_formulas_instead_of_latex_source(monkeypatch):
    def no_html(*_args, **_kwargs):
        raise AssertionError("write_html reprend le sens de la ligne précédente : ne plus l'utiliser")

    monkeypatch.setattr(FPDF, "write_html", no_html)
    exam = SimpleNamespace(
        id=1, title="Examen", description="", duration_minutes=60, questions_language="fr", score_cap=None
    )
    questions = [
        _question(1, "Calculer $\\int_0^1 x^2\\,dx$\n$$\n\\frac{a}{b}\n$$", [_option(1, "$\\frac{1}{3}$")]),
        _question(2, "מה הערך של n=3?\n\n| x | y |\n|---|---|\n| 1 | 2 |", [_option(2, "תשובה 1")]),
    ]
    data = exam_pdf.build_exam_pdf_bytes(exam, questions)
    text = "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(data)).pages)
    assert "Calculer" in text
    assert "\\int" not in text and "\\frac" not in text and "$" not in text
    assert "|---|" not in text
