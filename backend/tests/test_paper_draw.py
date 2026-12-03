"""Versions papier : tirage reproductible, mélange limité aux parties, corrigé figé, feuille de réponses."""

from collections import Counter
from io import BytesIO
from types import SimpleNamespace as NS

import pytest
from pypdf import PdfReader

from app.services.answer_sheet import (
    GRID_BOTTOM,
    GRID_TOP,
    PAGE_W,
    ROWS_PER_SHEET,
    SheetRow,
    build_answer_sheets,
    corner_markers,
    layout_sheets,
    qr_box,
    sheet_rows,
)
from app.services.exam_pdf import PdfLayout
from app.services.paper_draw import (
    NotEnoughVariety,
    answer_key,
    content_hash,
    correct_positions,
    draw_versions,
)

HE = PdfLayout(lang="he", rtl=True)


def _opt(oid: int, text: str, correct: bool = False):
    return NS(id=oid, order_index=oid, text=text, image_url=None, is_correct=correct)


def _qcm(qid: int, n: int = 4, section=None, texts=None, correct=(0,), kind="single"):
    texts = texts or [f"תשובה {j}" for j in range(n)]
    options = [_opt(100 * qid + j, t, j in correct) for j, t in enumerate(texts)]
    return NS(id=qid, order_index=qid, text=f"שאלה {qid}", options=options, question_type=kind,
              points=2, image_url=None, model_answer=None, section_id=section)


def _open(qid: int, section=None):
    return NS(id=qid, order_index=qid, text=f"שאלה פתוחה {qid}", options=[], question_type="open",
              points=10, image_url=None, model_answer=None, section_id=section)


def _draw(questions, sections=(), count=3, seed=7, **kw):
    kw.setdefault("shuffle_questions", True)
    kw.setdefault("shuffle_options", True)
    return draw_versions(questions, list(sections), seed=seed, count=count, **kw)


def test_same_seed_same_versions_and_all_different():
    questions = [_qcm(k) for k in range(1, 11)]
    first, second = _draw(questions), _draw(questions)
    assert [v.key() for v in first] == [v.key() for v in second]
    assert [v.label for v in first] == ["A", "B", "C"]
    assert len({v.key() for v in first}) == 3


def test_every_version_has_exactly_the_exam_questions_and_options():
    questions = [_qcm(k) for k in range(1, 9)] + [_open(9)]
    for version in _draw(questions, count=4):
        assert sorted(version.question_order) == [q.id for q in questions]
        assert set(version.option_orders) == {str(q.id) for q in questions if q.options}
        for q in questions[:8]:
            assert sorted(version.option_orders[str(q.id)]) == sorted(o.id for o in q.options)


def test_shuffle_stays_inside_each_section():
    sections = [NS(id=1), NS(id=2)]
    questions = [_qcm(k, section=1) for k in range(1, 6)] + [_qcm(k, section=2) for k in range(6, 11)]
    for version in _draw(questions, sections, count=4):
        assert set(version.question_order[:5]) == {1, 2, 3, 4, 5}
        assert set(version.question_order[5:]) == {6, 7, 8, 9, 10}


def test_pinned_option_last_and_letter_references_untouched():
    pinned = _qcm(1, texts=["אדום", "כחול", "ירוק", "כל התשובות נכונות"])
    letters = _qcm(2, texts=["5", "6", "7", "א ו-ב"])
    others = [_qcm(k) for k in range(3, 8)]
    for version in _draw([pinned, letters, *others], count=4):
        assert version.option_orders["1"][-1] == 103
        assert version.option_orders["2"] == [200, 201, 202, 203]


def test_no_option_shuffle_keeps_teacher_order():
    questions = [_qcm(k) for k in range(1, 6)]
    for version in _draw(questions, count=3, shuffle_options=False):
        for q in questions:
            assert version.option_orders[str(q.id)] == [o.id for o in q.options]


def test_identical_versions_are_refused():
    questions = [_qcm(1, n=2)]
    with pytest.raises(NotEnoughVariety):
        _draw(questions, count=3, shuffle_questions=False)
    assert len(_draw(questions, count=2, shuffle_questions=False)) == 2


def test_correct_answers_are_spread_over_positions():
    questions = [_qcm(k) for k in range(1, 41)]  # toujours la première option correcte dans l'examen
    by_id = {q.id: q for q in questions}
    for version in _draw(questions, count=4):
        counts = correct_positions(by_id, version.option_orders)
        assert max(counts.values()) - min(counts.get(p, 0) for p in range(4)) <= 1, counts


def test_answer_key_matches_option_orders():
    questions = [_qcm(1, correct=(1, 3), kind="multiple"), _qcm(2), _open(3)]
    by_id = {q.id: q for q in questions}
    for version in _draw(questions, count=2):
        key = answer_key(by_id, version)
        assert set(key) == {"1", "2"}
        assert key["1"] == {"correct": [101, 103], "points": 2.0, "multiple": True}
        for qid, entry in key.items():
            assert set(entry["correct"]) <= set(version.option_orders[qid])


def test_content_hash_changes_with_the_answer():
    questions = [_qcm(1), _qcm(2)]
    before = content_hash(questions)
    questions[1].options[0].is_correct = False
    questions[1].options[2].is_correct = True
    assert content_hash(questions) != before


# --- Feuille de réponses --------------------------------------------------------------------


def test_sheet_rows_follow_paper_numbering_and_skip_open_questions():
    order = [5, 9, 7]
    option_orders = {"5": [1, 2, 3, 4], "7": [8, 9, 10]}
    key = {"5": {"multiple": False}, "7": {"multiple": True}}
    assert sheet_rows(order, option_orders, key) == [SheetRow(1, 4, False), SheetRow(3, 3, True)]


def _no_overlap(boxes):
    for i, (x1, y1, w1, h1) in enumerate(boxes):
        for x2, y2, w2, h2 in boxes[i + 1:]:
            assert x1 + w1 <= x2 or x2 + w2 <= x1 or y1 + h1 <= y2 or y2 + h2 <= y1


@pytest.mark.parametrize("rtl", [True, False])
def test_sheet_geometry_fits_the_grid_and_splits_after_one_sheet(rtl):
    rows = [SheetRow(n, 4 + n % 6, False) for n in range(1, ROWS_PER_SHEET + 6)]
    pages = layout_sheets(rows, rtl=rtl)
    assert [len(p.rows) for p in pages] == [ROWS_PER_SHEET, 5]
    assert [p.sheet_no for p in pages] == [1, 2]
    for page in pages:
        boxes = [b for placed in page.rows for b in placed.boxes]
        boxes += [placed.number_box for placed in page.rows]
        _no_overlap(boxes + corner_markers() + [qr_box()])
        for x, y, w, h in boxes:
            assert 18 <= x and x + w <= PAGE_W - 18
            assert GRID_TOP <= y and y + h <= GRID_BOTTOM
    assert layout_sheets(rows, rtl=rtl) == pages


def test_hebrew_sheet_mirrors_the_boxes():
    row = [SheetRow(1, 4, False)]
    ltr = layout_sheets(row, rtl=False)[0].rows[0].boxes
    rtl = layout_sheets(row, rtl=True)[0].rows[0].boxes
    assert rtl[0][0] > rtl[-1][0], "« א » à droite"
    assert [round(PAGE_W - x - w, 6) for x, _, w, _ in rtl] == [round(x, 6) for x, *_ in ltr]


def _rects(page) -> Counter:
    """Rectangles tracés (pt), au format écrit par fpdf2."""
    content = page.get_contents().get_data().decode("latin-1").split("\n")
    return Counter(line.rsplit(" re", 1)[0] for line in content if " re " in f"{line} ")


def test_drawn_boxes_are_where_the_reader_will_look():
    rows = [SheetRow(n, 4, n % 3 == 0) for n in range(1, 30)]
    data = build_answer_sheets(layout=HE, title="מבחן", label="A", public_code="ABCD2345", rows=rows)
    page = PdfReader(BytesIO(data)).pages[0]
    drawn = _rects(page)
    k = 72 / 25.4
    height = 297
    for placed in layout_sheets(rows, rtl=True)[0].rows:
        for x, y, w, h in placed.boxes:
            expected = f"{x * k:.2f} {(height - y) * k:.2f} {w * k:.2f} {-h * k:.2f}"
            assert drawn[expected] >= 1, expected
    for x, y, w, h in corner_markers():
        assert drawn[f"{x * k:.2f} {(height - y) * k:.2f} {w * k:.2f} {-h * k:.2f}"] >= 1
    assert len(page.images) == 1  # QR


def test_no_sheet_without_qcm():
    assert build_answer_sheets(layout=HE, title="מבחן", label="A", public_code="X", rows=[]) is None
