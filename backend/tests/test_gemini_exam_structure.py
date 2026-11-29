"""Examen reproduit depuis un fichier : blocs EXAM / SECTION séparés des questions."""

import pytest
from fastapi import HTTPException

from app.services.gemini_exam_structure import (
    extract_structure,
    render_with_structure,
    structure_after_refine,
)
from app.services.gemini_qcm_batch import validate_reproduced_raw
from app.services.gemini_reproduce_prompt import build_reproduce_prompt
from app.services.gemini_question_prompt import is_generation_prompt

RAW = """---
EXAM
Duration: 90
ScoreCap: 100
Instructions:
חומר עזר: אסור.
ציון סופי לא יעלה על 100.
---
SECTION חלק א'
Answer: all
Instructions:
יש לענות על השאלה.
---
Q1 [open] (60 pt)
כתבו פונקציה.
---
SECTION חלק ב'
Answer: 2
Instructions:
יש לענות על 2 מתוך 3 שאלות.
---
Q2 [single] (7 pt)
מה הפלט?
A) 4 3 5 *
B) 4 4 5
---
Q3 [single] (7 pt)
מה הפלט?
A) 7 *
B) 3
---
Q4 [single] (7 pt)
מה הפלט?
A) 1 *
B) 2"""


def test_structure_is_split_from_questions():
    questions, structure = extract_structure(RAW)
    assert "EXAM" not in questions and "SECTION" not in questions
    assert questions.startswith("Q1 [open] (60 pt)") and questions.count("---") == 3
    assert structure["instructions"] == "חומר עזר: אסור.\nציון סופי לא יעלה על 100."
    assert structure["score_cap"] == 100 and structure["duration_minutes"] == 90


def test_sections_carry_rule_and_question_numbers():
    part_a, part_b = extract_structure(RAW)[1]["sections"]
    assert (part_a["title"], part_a["required_count"], part_a["q_nums"]) == ("חלק א'", None, [1])
    assert (part_b["title"], part_b["required_count"], part_b["q_nums"]) == ("חלק ב'", 2, [2, 3, 4])
    assert part_b["instructions"] == "יש לענות על 2 מתוך 3 שאלות."


def test_section_glued_to_its_first_question_is_split():
    raw = "---\nSECTION חלק א'\nAnswer: 1\nQ1 [open] (5 pt)\nשאלה\n---\nQ2 [open] (5 pt)\nשאלה"
    questions, structure = extract_structure(raw)
    assert questions == "Q1 [open] (5 pt)\nשאלה\n---\nQ2 [open] (5 pt)\nשאלה"
    assert structure["sections"][0]["q_nums"] == [1, 2]


def test_raw_without_structure_is_untouched():
    raw = "---\nQ1 [open] (1 pt)\nשאלה"
    assert extract_structure(raw) == (raw, None)


def test_reproduced_questions_accept_any_count_but_need_running_numbers():
    questions, _ = extract_structure(RAW)
    assert validate_reproduced_raw(questions).accepted_count == 4
    with pytest.raises(HTTPException) as wrong:
        validate_reproduced_raw("Q2 [open] (1 pt)\nשאלה")
    assert wrong.value.status_code == 502


def test_reproduce_prompt_asks_for_a_transcription():
    prompt = build_reproduce_prompt("מבחן אמצע", "### Source exam: exam.docx")
    assert is_generation_prompt(prompt)
    assert "SECTION" in prompt and "Answer: <all | N>" in prompt and "exam.docx" in prompt


def test_rendered_history_gives_back_the_same_structure():
    questions, structure = extract_structure(RAW)
    rendered = render_with_structure(questions, structure)
    assert rendered.startswith("---\nEXAM\nDuration: 90\nScoreCap: 100\n")
    assert extract_structure(rendered) == (questions, structure)
    assert render_with_structure(questions, None) == questions


def test_refine_without_blocks_keeps_parts_only_when_numbering_is_unchanged():
    questions, structure = extract_structure(RAW)
    reworded = questions.replace("כתבו פונקציה.", "כתבו פונקציה בשם series.")
    assert structure_after_refine(structure, questions, reworded) == structure
    shorter = questions.rsplit("\n---\n", 1)[0]
    after = structure_after_refine(structure, questions, shorter)
    assert after["sections"] == [] and after["score_cap"] == 100
    assert structure_after_refine(None, questions, shorter) is None
