"""Tirage des versions papier d'un examen : ordre des questions et des options, corrigé figé.

Fonctions pures (aucun accès base) : même graine → mêmes versions.
"""

from __future__ import annotations

import hashlib
import json
import random
import string
from collections import Counter
from dataclasses import dataclass, field
from secrets import choice

from app.models.enums import QuestionType
from app.services.exam_sections import paper_order
from app.services.option_shuffle import shuffled_options

MAX_VERSIONS = 8
DRAW_ATTEMPTS = 8  # tirages essayés par version ; on garde le mieux équilibré
VERSION_LABELS = string.ascii_uppercase[:MAX_VERSIONS]
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0/O, 1/I
PUBLIC_CODE_LENGTH = 8
QCM_TYPES = {QuestionType.SINGLE, QuestionType.MULTIPLE, "single", "multiple"}


class NotEnoughVariety(ValueError):
    """Pas assez de questions ou d'options à mélanger pour obtenir des versions toutes différentes."""


@dataclass
class VersionDraw:
    label: str
    question_order: list[int]
    option_orders: dict[str, list[int]] = field(default_factory=dict)

    def key(self) -> tuple:
        return (tuple(self.question_order), tuple(sorted((k, tuple(v)) for k, v in self.option_orders.items())))


def is_qcm(question) -> bool:
    return question.question_type in QCM_TYPES and len(question.options) > 0


def _sorted_options(question) -> list:
    return sorted(question.options, key=lambda o: (o.order_index, o.id))


OPTION_CANDIDATES = 6  # mélanges essayés par question pour équilibrer les positions des bonnes réponses


def _balanced_options(question, rng: random.Random, used: Counter) -> list:
    """Parmi quelques mélanges, celui dont les bonnes réponses tombent sur les positions les moins utilisées."""
    options = _sorted_options(question)
    best: tuple[int, list] | None = None
    for _ in range(OPTION_CANDIDATES):
        candidate = shuffled_options(options, rng, lambda o: o.text or "")
        cost = sum(used[i] for i, o in enumerate(candidate) if o.is_correct)
        if best is None or cost < best[0]:
            best = (cost, candidate)
    return best[1]


def _draw_once(questions, sections, rng: random.Random, *, shuffle_questions: bool, shuffle_options: bool):
    ordered = paper_order(list(questions), sections, rng, shuffle=shuffle_questions)
    option_orders: dict[str, list[int]] = {}
    used: Counter = Counter()
    for question in ordered:
        if not is_qcm(question):
            continue
        options = _balanced_options(question, rng, used) if shuffle_options else _sorted_options(question)
        for position, option in enumerate(options):
            if option.is_correct:
                used[position] += 1
        option_orders[str(question.id)] = [o.id for o in options]
    return [q.id for q in ordered], option_orders


def correct_positions(questions_by_id: dict, option_orders: dict[str, list[int]]) -> Counter:
    """Nombre de bonnes réponses à chaque position (0 = première case) sur toute la version."""
    counts: Counter = Counter()
    for qid, order in option_orders.items():
        question = questions_by_id[int(qid)]
        correct = {o.id for o in question.options if o.is_correct}
        for position, option_id in enumerate(order):
            if option_id in correct:
                counts[position] += 1
    return counts


def imbalance(counts: Counter, option_counts: list[int]) -> float:
    """Écart à une répartition uniforme des bonnes réponses entre les positions possibles."""
    if not option_counts:
        return 0.0
    positions = max(option_counts)
    total = sum(counts.values())
    if not total:
        return 0.0
    expected = total / positions
    return sum((counts.get(p, 0) - expected) ** 2 for p in range(positions))


def draw_versions(
    questions,
    sections,
    *,
    seed: int,
    count: int,
    shuffle_questions: bool,
    shuffle_options: bool,
) -> list[VersionDraw]:
    """`count` versions, toutes différentes quand count > 1, bonnes réponses au mieux réparties."""
    if not 1 <= count <= MAX_VERSIONS:
        raise ValueError("count")
    by_id = {q.id: q for q in questions}
    option_counts = [len(q.options) for q in questions if is_qcm(q)]
    versions: list[VersionDraw] = []
    seen: set[tuple] = set()
    for index in range(count):
        best: tuple[float, VersionDraw] | None = None
        for attempt in range(DRAW_ATTEMPTS):
            rng = random.Random(f"{seed}:{index}:{attempt}")
            order, option_orders = _draw_once(
                questions, sections, rng,
                shuffle_questions=shuffle_questions, shuffle_options=shuffle_options,
            )
            draw = VersionDraw(VERSION_LABELS[index], order, option_orders)
            if count > 1 and draw.key() in seen:
                continue
            score = imbalance(correct_positions(by_id, option_orders), option_counts)
            if best is None or score < best[0]:
                best = (score, draw)
        if best is None:
            raise NotEnoughVariety()
        versions.append(best[1])
        seen.add(best[1].key())
    return versions


def answer_key(questions_by_id: dict, draw: VersionDraw) -> dict[str, dict]:
    """Corrigé figé : bonnes options, points et type de chaque QCM de la version."""
    key: dict[str, dict] = {}
    for qid in draw.option_orders:
        question = questions_by_id[int(qid)]
        key[qid] = {
            "correct": [o.id for o in _sorted_options(question) if o.is_correct],
            "points": float(question.points or 0),
            "multiple": question.question_type in (QuestionType.MULTIPLE, "multiple"),
        }
    return key


def content_hash(questions) -> str:
    """Empreinte du contenu imprimé (textes, options, bonnes réponses, points, parties)."""
    payload = [
        {
            "id": q.id,
            "text": q.text or "",
            "type": str(q.question_type),
            "points": float(q.points or 0),
            "section": q.section_id,
            "image": q.image_url or "",
            "options": [
                [o.id, o.text or "", bool(o.is_correct), o.image_url or ""] for o in _sorted_options(q)
            ],
        }
        for q in sorted(questions, key=lambda q: q.id)
    ]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False).encode("utf-8")).hexdigest()


def new_public_code() -> str:
    return "".join(choice(_CODE_ALPHABET) for _ in range(PUBLIC_CODE_LENGTH))
