"""Lecture des cases d'une feuille scannée à partir des taux de remplissage envoyés par le navigateur."""

from types import SimpleNamespace

from app.services import answer_sheet
from app.services.scan_sheets import (
    FLAG_CIRCLED,
    FLAG_DOUBTFUL,
    FLAG_SEVERAL,
    FLAG_UNREAD,
    read_row,
    read_sheet,
    version_sheets,
)


def test_clear_single_mark():
    reading = read_row([0.02, 0.85, 0.05, 0.0], None, multiple=False, option_count=4)
    assert reading.positions == [1] and reading.flag is None


def test_blank_row_is_a_valid_answer():
    reading = read_row([0.01, 0.03, 0.0], [0, 0, 0], multiple=False, option_count=3)
    assert reading.positions == [] and reading.flag is None


def test_half_filled_box_is_doubtful():
    reading = read_row([0.9, 0.3, 0.0], None, multiple=False, option_count=3)
    assert reading.positions == [0] and reading.flag == FLAG_DOUBTFUL


def test_two_marks_on_single_answer_question():
    assert read_row([0.9, 0.8, 0.0], None, multiple=False, option_count=3).flag == FLAG_SEVERAL
    multiple = read_row([0.9, 0.8, 0.0], None, multiple=True, option_count=3)
    assert multiple.positions == [0, 1] and multiple.flag is None


def test_circled_box_and_missing_reading():
    assert read_row([0.9, 0.0], [0.3, 0.0], multiple=False, option_count=2).flag == FLAG_CIRCLED
    assert read_row([0.9], None, multiple=False, option_count=2).flag == FLAG_UNREAD


def _version(count: int, options: int = 4):
    order = list(range(100, 100 + count)) + [999]  # 999 : question ouverte, sans ligne
    return SimpleNamespace(
        question_order=order,
        option_orders={str(q): [q * 10 + j for j in range(options)] for q in order[:-1]},
        answer_key={str(q): {"multiple": q == 101} for q in order[:-1]},
    )


def test_version_sheets_match_printed_layout():
    version = _version(answer_sheet.ROWS_PER_SHEET + 3)
    pages = version_sheets(version, rtl=True, layout_version=1)
    assert sorted(pages) == [1, 2]
    assert len(pages[1]) == answer_sheet.ROWS_PER_SHEET and len(pages[2]) == 3
    first = pages[1][0]
    assert first.question_id == 100 and first.number == 1 and first.option_ids == [1000, 1001, 1002, 1003]
    assert pages[1][1].multiple is True
    rows = answer_sheet.sheet_rows(version.question_order, version.option_orders, version.answer_key)
    printed = answer_sheet.layout_sheets(rows, rtl=True)
    assert first.boxes == printed[0].rows[0].boxes
    assert pages[2][0].question_id == 100 + answer_sheet.ROWS_PER_SHEET


def test_read_sheet_maps_positions_to_option_ids():
    questions = version_sheets(_version(2), rtl=False, layout_version=1)[1]
    detected, flags, fill = read_sheet(
        questions, {"100": {"fill": [0, 0, 0.9, 0], "ring": []}, "101": {"fill": [0.9, 0, 0.9, 0.2]}}
    )
    assert detected == {"100": [1002], "101": [1010, 1012]}
    assert flags == {"101": FLAG_DOUBTFUL}
    assert fill["100"]["fill"] == [0, 0, 0.9, 0]
