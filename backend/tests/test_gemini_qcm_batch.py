"""Lecture du texte de question quand le modèle colle le titre, un --- ou Solution:."""

import pytest
from fastapi import HTTPException

from app.services.gemini_batch_plan import GeminiBatchSlice
from app.services.gemini_qcm_batch import extract_block_stem, validate_batch_raw
from app.services.qcm_solutions import strip_solutions

_BATCH = GeminiBatchSlice(from_q=1, count=1)


def _accept(raw: str) -> list[str]:
    return validate_batch_raw(raw, _BATCH, prior_stems=[], plan_total=1).stems


def test_question_on_the_header_line_is_the_stem():
    raw = "---\nQ1 [single] (1 pt) מהי בירת ישראל?\nA) תל אביב\nB) ירושלים *"
    assert _accept(raw) == ["מהי בירת ישראל?"]
    assert extract_block_stem("Q1 [open] (2 pt) הסבירו מיון מהיר.") == "הסבירו מיון מהיר."


def test_separator_under_the_header_stays_one_question():
    raw = "---\nQ1 [single] (1 pt)\n---\nמהי בירת ישראל?\nA) תל אביב\nB) ירושלים *"
    assert _accept(raw) == ["מהי בירת ישראל?"]


def test_text_after_solution_is_not_the_question():
    raw = "---\nQ1 [single] (1 pt)\nSolution: לכן log n.\nמהי מורכבות החיפוש?\nA) O(1)\nB) O(log n) *"
    clean, solutions = strip_solutions(raw)
    assert "מהי מורכבות החיפוש?" in solutions[1]
    assert "מהי מורכבות החיפוש?" not in clean
    with pytest.raises(HTTPException) as exc:
        _accept(clean)
    assert "ללא טקסט" in exc.value.detail


def test_multiline_solution_without_question_is_rejected():
    raw = (
        "---\nQ1 [single] (1 pt)\n"
        "Solution: בכל צעד הטווח נחצה.\n"
        "לכן התשובה היא log n.\n"
        "A) O(1)\nB) O(log n) *"
    )
    clean, solutions = strip_solutions(raw)
    assert "בכל צעד" in solutions[1] and "log n" in solutions[1]
    assert "לכן" not in clean
    with pytest.raises(HTTPException) as exc:
        _accept(clean)
    assert "ללא טקסט" in exc.value.detail


def test_multiline_solution_after_the_question_is_removed():
    raw = (
        "---\nQ1 [single] (1 pt)\n"
        "מהי מורכבות החיפוש?\n"
        "Solution: בכל צעד הטווח נחצה.\n"
        "לכן log n.\n"
        "A) O(1)\nB) O(log n) *"
    )
    clean, solutions = strip_solutions(raw)
    assert solutions[1] == "בכל צעד הטווח נחצה.\nלכן log n."
    assert _accept(clean) == ["מהי מורכבות החיפוש?"]


def test_header_and_options_without_text_still_fail():
    raw = "---\nQ1 [single] (1 pt)\nA) כן *\nB) לא"
    with pytest.raises(HTTPException) as exc:
        _accept(raw)
    assert exc.value.status_code == 502
    assert "ללא טקסט" in exc.value.detail
