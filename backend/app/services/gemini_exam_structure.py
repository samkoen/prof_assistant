"""Structure d'un examen reproduit depuis un fichier : consigne générale, parties, « N sur M », plafond.

Le modèle écrit des blocs EXAM / SECTION entre les questions ; on les retire du brut QCM
et on garde la structure à part (appliquée à l'examen quand le professeur accepte).
"""

import re

from app.services.gemini_qcm_batch import split_qcm_blocks

_EXAM_RE = re.compile(r"^\s*[#*]*\s*EXAM\b[\s:*]*$", re.IGNORECASE)
_SECTION_RE = re.compile(r"^\s*[#*]*\s*SECTION\b\**\s*[:\-–]?\s*(.*?)\**\s*$", re.IGNORECASE)
_FIELD_RE = re.compile(r"^\s*\**(Answer|ScoreCap|Duration|Instructions)\**\s*:\s*(.*)$", re.IGNORECASE)
_QUESTION_RE = re.compile(r"^\s*Q(\d+)\b", re.IGNORECASE)
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


def _first_line(block: str) -> str:
    return next((line for line in block.splitlines() if line.strip()), "")


def _is_directive(block: str) -> bool:
    first = _first_line(block)
    return bool(_EXAM_RE.match(first) or _SECTION_RE.match(first))


def _split_trailing_question(block: str) -> tuple[str, str]:
    """Un bloc SECTION suivi d'une question sans « --- » : on sépare les deux."""
    lines = block.splitlines()
    index = next((i for i, line in enumerate(lines) if _QUESTION_RE.match(line)), None)
    if index is None:
        return block, ""
    return "\n".join(lines[:index]), "\n".join(lines[index:]).strip()


def _number(value: str) -> float | None:
    match = _NUMBER_RE.search(value)
    return float(match.group()) if match else None


def _fields(block: str) -> dict[str, str]:
    """Champs « Nom: valeur » du bloc ; tout ce qui suit « Instructions: » est la consigne."""
    out: dict[str, str] = {}
    lines = block.strip().splitlines()[1:]
    for index, line in enumerate(lines):
        match = _FIELD_RE.match(line)
        if not match:
            continue
        key = match.group(1).lower()
        if key == "instructions":
            out[key] = "\n".join([match.group(2), *lines[index + 1 :]]).strip()
            break
        out[key] = match.group(2).strip()
    return out


def _required_count(value: str | None) -> int | None:
    number = _number(value or "")
    return int(number) if number and number >= 1 else None


def _section(block: str) -> dict:
    fields = _fields(block)
    title = _SECTION_RE.match(_first_line(block)).group(1).strip()
    return {
        "title": title,
        "instructions": fields.get("instructions", ""),
        "required_count": _required_count(fields.get("answer")),
        "q_nums": [],
    }


def _exam_fields(block: str) -> dict:
    fields = _fields(block)
    duration = _number(fields.get("duration", ""))
    return {
        "instructions": fields.get("instructions", ""),
        "score_cap": _number(fields.get("scorecap", "")),
        "duration_minutes": int(duration) if duration else None,
    }


def _question_number(block: str) -> int | None:
    match = _QUESTION_RE.match(_first_line(block))
    return int(match.group(1)) if match else None


def extract_structure(raw: str) -> tuple[str, dict | None]:
    """Sépare le brut en (questions seules, structure). Sans bloc EXAM/SECTION : (brut, None)."""
    blocks = split_qcm_blocks(raw)
    if not any(_is_directive(block) for block in blocks):
        return raw, None
    exam: dict = {"instructions": "", "score_cap": None, "duration_minutes": None}
    sections: list[dict] = []
    questions: list[str] = []
    for block in blocks:
        directive, question = _split_trailing_question(block) if _is_directive(block) else ("", block)
        if directive and _EXAM_RE.match(_first_line(directive)):
            exam = _exam_fields(directive)
        elif directive:
            sections.append(_section(directive))
        if not question:
            continue
        questions.append(question)
        number = _question_number(question)
        if sections and number is not None:
            sections[-1]["q_nums"].append(number)
    structure = {**exam, "sections": [s for s in sections if s["q_nums"]]}
    return "\n---\n".join(questions), structure


def question_numbers(raw: str) -> list[int]:
    numbers = [_question_number(block) for block in split_qcm_blocks(raw)]
    return [n for n in numbers if n is not None]


def _exam_block(structure: dict) -> str:
    lines = ["EXAM"]
    if structure.get("duration_minutes"):
        lines.append(f"Duration: {structure['duration_minutes']}")
    if structure.get("score_cap"):
        lines.append(f"ScoreCap: {structure['score_cap']:g}")
    return "\n".join([*lines, "Instructions:", structure.get("instructions") or ""]).strip()


def _section_block(section: dict) -> str:
    answer = section.get("required_count") or "all"
    lines = [f"SECTION {section.get('title') or ''}".strip(), f"Answer: {answer}"]
    return "\n".join([*lines, "Instructions:", section.get("instructions") or ""]).strip()


def render_with_structure(questions_raw: str, structure: dict | None) -> str:
    """Brut complet (EXAM, SECTION, questions) tel que le modèle l'a écrit : sert d'historique de la conversation."""
    if not structure:
        return questions_raw
    first_of = {s["q_nums"][0]: s for s in structure.get("sections") or [] if s.get("q_nums")}
    blocks = [_exam_block(structure)]
    for block in split_qcm_blocks(questions_raw):
        section = first_of.get(_question_number(block))
        if section:
            blocks.append(_section_block(section))
        blocks.append(block)
    return "---\n" + "\n---\n".join(blocks)


def structure_after_refine(structure: dict | None, old_raw: str, new_raw: str) -> dict | None:
    """Réponse sans bloc SECTION : les parties ne restent valables que si la numérotation n'a pas bougé."""
    if not structure or question_numbers(old_raw) == question_numbers(new_raw):
        return structure
    return {**structure, "sections": []}
