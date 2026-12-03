"""Détection RTL/LTR à partir du contenu des questions."""

from __future__ import annotations

from app.models.exam import Question
from app.utils.content_direction import _text_looks_hebrew


def text_looks_hebrew(text: str) -> bool:
    """Majorité de lettres hébraïques, formules LaTeX exclues."""
    return _text_looks_hebrew(text)


def _sample_from_question(question: Question) -> str:
    opts = sorted(question.options, key=lambda o: o.order_index)
    parts = [question.text or "", *[o.text or "" for o in opts]]
    return "\n".join(p for p in parts if p.strip())


def exam_content_is_rtl(questions: list[Question]) -> bool:
    if not questions:
        return True
    ordered = sorted(questions, key=lambda q: (q.order_index, q.id))
    return text_looks_hebrew(_sample_from_question(ordered[0]))
