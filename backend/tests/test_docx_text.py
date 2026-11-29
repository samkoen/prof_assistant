"""Fichier Word joint à l'IA : converti en texte (Gemini répond 500 à un .docx brut)."""

from types import SimpleNamespace

from app.models.exam_gemini_source import ExamGeminiSourceType
from app.services.ai_attachments import gemini_inline_payload
from app.services.docx_text import docx_to_text
from app.services.exam_gemini_source_extract import extract_text_from_bytes
from app.services.gemini_source_prompt import build_reproduce_package, build_sources_package
from tests.docx_samples import cell, make_docx, paragraph, subscript, table


def _docx_source(data: bytes, name: str = "exam.docx"):
    return SimpleNamespace(
        id=1,
        original_filename=name,
        source_type=ExamGeminiSourceType.EXERCISES_FILE,
        storage_path=f"ephemeral://1/{name}",
        file_data=data,
        extracted_text="",
        use_as_content=False,
        use_as_style=True,
    )


def test_paragraphs_keep_document_order():
    text = docx_to_text(make_docx(paragraph("חלק א'") + paragraph("int x = 3;")))
    assert text == "חלק א'\nint x = 3;"


def test_formula_subscript_is_readable():
    assert docx_to_text(make_docx(subscript("a", "n-1"))) == "a_(n-1)"


def test_side_by_side_code_cells_are_stacked_under_their_titles():
    body = table(cell("אפשרות א'") + cell("אפשרות ב'"), cell("int x;", "x = 1;") + cell("int y;", "y = 2;"))
    assert docx_to_text(make_docx(body)) == "אפשרות א':\nint x;\nx = 1;\n\nאפשרות ב':\nint y;\ny = 2;"


def test_long_answer_lines_are_shortened():
    assert docx_to_text(make_docx(paragraph("תשובה: " + "_" * 300))) == "תשובה: ______"


def test_unreadable_file_gives_empty_text():
    assert docx_to_text(b"not a zip") == ""
    assert extract_text_from_bytes(b"not a zip", ".docx") == ""


def test_docx_is_sent_to_gemini_as_plain_text():
    raw, mime = gemini_inline_payload(make_docx(paragraph("שאלה 1")), ".docx")
    assert mime == "text/plain" and raw.decode("utf-8") == "שאלה 1"


def test_office_formats_gemini_rejects_are_not_attached_raw():
    assert gemini_inline_payload(b"\xd0\xcf\x11\xe0", ".doc") is None
    assert gemini_inline_payload(b"PK\x03\x04", ".pptx") is None
    assert gemini_inline_payload(b"%PDF", ".pdf") == (b"%PDF", "application/pdf")


def test_docx_source_is_attached_in_both_modes():
    src = _docx_source(make_docx(paragraph("שאלה 1")))
    for package in (build_sources_package([src]), build_reproduce_package([src])):
        assert [a.mime_type for a in package.attachments] == ["text/plain"]
        assert "exam.docx" in package.block
    assert "do not copy" not in build_reproduce_package([src]).block
