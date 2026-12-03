"""Entête du PDF d'examen : champs, logo, noir et blanc, rappel d'entête et « page x / y »."""

from io import BytesIO
from types import SimpleNamespace

from PIL import Image
from pypdf import PdfReader

from app.schemas.pdf_header import PdfHeaderFields, PdfHeaderOverrides, PdfStudentFields
from app.services.exam_pdf import COLOR_PRIMARY, build_exam_pdf_bytes
from app.services.pdf_header import apply_overrides


def _option(oid: int, text: str, correct: bool = False):
    return SimpleNamespace(id=oid, order_index=oid, text=text, image_url=None, is_correct=correct)


def _question(qid: int, text: str):
    options = [_option(10 * qid + j, f"{text} — option {j}", j == 0) for j in range(4)]
    return SimpleNamespace(
        id=qid, order_index=qid, text=text, options=options, question_type="single",
        points=5, image_url=None, model_answer=None, section_id=None,
    )


def _exam(lang: str = "fr", title: str = "Examen final"):
    return SimpleNamespace(
        id=1, title=title, description="", duration_minutes=90,
        questions_language=lang, score_cap=None, scope_group_name=None,
    )


def _french_questions(count: int = 12):
    return [_question(k, f"Question {k} : que vaut x ?") for k in range(1, count + 1)]


def _hebrew_questions(count: int = 12):
    return [_question(k, f"שאלה {k}: מה הפלט של התוכנית?") for k in range(1, count + 1)]


def _full_header(**changes) -> PdfHeaderFields:
    values = dict(
        title="Examen final",
        course_name="Informatique",
        class_name="Terminale 2",
        exam_date="2026-12-15",
        duration_minutes=90,
        institution_name="Lycée Exemple",
        teacher_name="M. Dupont",
        instructions="Répondre à toutes les questions.\nPas de calculatrice.",
        allowed_material="Une feuille A4 recto",
        student_fields=PdfStudentFields(name=True, id_number=True, class_name=True),
    )
    values.update(changes)
    return PdfHeaderFields(**values)


def _reader(data: bytes) -> PdfReader:
    return PdfReader(BytesIO(data))


def _text(page) -> str:
    return " ".join((page.extract_text() or "").split())


def _uses_fill(page, rgb: tuple[int, int, int]) -> bool:
    fill = " ".join(f"{c / 255:.4f}".rstrip("0").rstrip(".") for c in rgb)
    content = page.get_contents().get_data().decode("latin-1")
    return f"{fill} rg" in content


def test_full_header_prints_every_field_on_the_first_page():
    data = build_exam_pdf_bytes(_exam(), _french_questions(), header=_full_header(), color=False)
    first = _text(_reader(data).pages[0])
    for expected in (
        "Lycée Exemple", "Examen final", "Informatique", "Classe : Terminale 2",
        "Date : 15.12.2026", "Durée : 90 min", "Total : 60 pts", "Enseignant : M. Dupont",
        "Consignes :", "Pas de calculatrice.", "Matériel autorisé :", "Une feuille A4 recto",
        "Nom :", "N° :",
    ):
        assert expected in first, expected


def test_empty_header_has_no_student_lines_nor_notes():
    header = PdfHeaderFields(
        title="Examen final",
        show_total_points=False,
        student_fields=PdfStudentFields(name=False, id_number=False),
    )
    first = _text(_reader(build_exam_pdf_bytes(_exam(), _french_questions(), header=header)).pages[0])
    assert "Examen final" in first
    for absent in ("Nom :", "N° :", "Consignes", "Total", "Enseignant"):
        assert absent not in first, absent


def test_hidden_duration_and_hidden_student_field():
    header = _full_header(duration_minutes=0, student_fields=PdfStudentFields(name=True, id_number=False))
    first = _text(_reader(build_exam_pdf_bytes(_exam(), _french_questions(), header=header)).pages[0])
    assert "Durée" not in first
    assert "Nom :" in first and "N° :" not in first


def test_following_pages_carry_title_and_page_count():
    data = build_exam_pdf_bytes(_exam(), _french_questions(), header=_full_header(title="Contrôle 3"))
    pages = _reader(data).pages
    total = len(pages)
    assert total > 2
    for number, page in enumerate(pages, start=1):
        text = _text(page)
        assert f"Page {number} / {total}" in text
        if number > 1:
            assert "Contrôle 3" in text


def test_black_and_white_has_no_blue_band():
    questions = _french_questions(3)
    color = _reader(build_exam_pdf_bytes(_exam(), questions, header=_full_header(), color=True)).pages[0]
    bw = _reader(build_exam_pdf_bytes(_exam(), questions, header=_full_header(), color=False)).pages[0]
    assert _uses_fill(color, COLOR_PRIMARY)
    assert not _uses_fill(bw, COLOR_PRIMARY)


def test_logo_is_drawn_and_a_missing_logo_is_ignored(tmp_path):
    logo = tmp_path / "logo.png"
    Image.new("RGB", (300, 120), (200, 30, 30)).save(logo)
    questions = _french_questions(2)
    with_logo = _reader(build_exam_pdf_bytes(_exam(), questions, header=_full_header(), logo=logo))
    assert len(with_logo.pages[0].images) == 1
    hidden = _full_header(show_logo=False)
    assert not _reader(build_exam_pdf_bytes(_exam(), questions, header=hidden, logo=logo)).pages[0].images
    missing = build_exam_pdf_bytes(_exam(), questions, header=_full_header(), logo=tmp_path / "absent.png")
    assert "Lycée Exemple" in _text(_reader(missing).pages[0])


def test_hebrew_header_labels():
    header = _full_header(
        title="מבחן סוף סמסטר", institution_name="תיכון הדוגמה", teacher_name="ישראל ישראלי",
        instructions="יש לענות על כל השאלות.", allowed_material="דף נוסחאות",
    )
    data = build_exam_pdf_bytes(_exam("he", "מבחן סוף סמסטר"), _hebrew_questions(), header=header)
    raw = _reader(data).pages[0].extract_text() or ""
    # pypdf lit l'hébreu dans l'ordre visuel : on cherche les mots, pas les phrases.
    for word in ("ישראלי", "הדוגמה", "נוסחאות", "15.12.2026"):
        assert word in raw or word[::-1] in raw, word


def test_teacher_copy_replaces_student_lines():
    data = build_exam_pdf_bytes(
        _exam(), _french_questions(2), header=_full_header(), include_answers=True, color=False
    )
    first = _text(_reader(data).pages[0])
    assert "Document enseignant" in first
    assert "Nom :" not in first


def test_overrides_replace_only_the_fields_they_carry():
    defaults = _full_header()
    merged = apply_overrides(
        defaults,
        PdfHeaderOverrides(exam_date="2027-01-10", student_fields=PdfStudentFields(name=True, id_number=False)),
    )
    assert merged.exam_date == "2027-01-10"
    assert merged.student_fields.id_number is False
    assert merged.institution_name == defaults.institution_name
    assert merged.title == defaults.title
