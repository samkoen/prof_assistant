"""Reproduction d'un examen depuis un fichier : une requête, toutes les questions + la structure."""

import logging

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import func, select

from app.models.exam import Exam, ExamSection, Question
from app.models.exam_gemini_generation import ExamGeminiGenerationSession
from app.schemas.exam import ExamSectionBody
from app.services.exam_gemini_source_service import load_sources_for_generation
from app.services.exam_sections import add_section, list_sections
from app.services.gemini_batch_plan import GeminiBatchSlice, plan_to_params
from app.services.gemini_exam_structure import extract_structure, render_with_structure
from app.services.gemini_qcm_batch import (
    BatchValidationResult,
    batch_retry_hint,
    merge_accumulated_raw,
    validate_reproduced_raw,
)
from app.services.gemini_reproduce_prompt import build_reproduce_prompt
from app.services.gemini_source_prompt import SourcesPackage, build_reproduce_package
from app.services.qcm_solutions import strip_solutions

logger = logging.getLogger(__name__)

MAX_REPRODUCE_RETRIES = 2
_MAX_DURATION_MINUTES = 300


async def _load_package(session: ExamGeminiGenerationSession, params: dict, db: AsyncSession) -> SourcesPackage:
    ids = params.get("source_ids") or []
    sources = await load_sources_for_generation(session.exam_id, session.teacher_id, ids, db)
    if not sources:
        raise HTTPException(status_code=400, detail="יש לצרף את קובץ המבחן לשחזור")
    return build_reproduce_package(sources)


async def _reproduce_raw(
    exam_title: str | None, package: SourcesPackage
) -> tuple[str, BatchValidationResult, dict[int, str], dict | None]:
    """Renvoie (prompt, questions validées, solutions, structure) ; nouvel essai si le format est faux."""
    from app.services.gemini_batch_runner import _call_batch_model

    retry_hint: str | None = None
    for attempt in range(MAX_REPRODUCE_RETRIES + 1):
        prompt = build_reproduce_prompt(exam_title, package.block, retry_hint)
        raw, solutions = strip_solutions(await _call_batch_model(prompt, package.attachments))
        questions_raw, structure = extract_structure(raw)
        try:
            return prompt, validate_reproduced_raw(questions_raw), solutions, structure
        except HTTPException as exc:
            if exc.status_code != 502 or attempt >= MAX_REPRODUCE_RETRIES:
                raise
            retry_hint = batch_retry_hint(
                attempt,
                exc.detail,
                attempts=MAX_REPRODUCE_RETRIES + 1,
                follow="Follow the required format exactly.",
            )
    raise HTTPException(status_code=502, detail="המודל לא החזיר שאלות")


async def run_reproduce(session: ExamGeminiGenerationSession, exam: Exam, db: AsyncSession) -> None:
    from app.services.gemini_batch_runner import (
        _params,
        _record_batch_exchange,
        _save_params,
        _store_answer_checks,
    )

    params = _params(session)
    package = await _load_package(session, params, db)
    prompt, result, solutions, structure = await _reproduce_raw(exam.title, package)
    await _store_answer_checks(params, result.normalized_raw, solutions, replace=True)
    params["accumulated_raw"] = merge_accumulated_raw("", result.normalized_raw)
    params["batch_plan"] = plan_to_params([GeminiBatchSlice(from_q=1, count=result.accepted_count)])
    params["completed_batches"] = 1
    params["structure"] = structure
    session.last_raw_text = params["accumulated_raw"]
    _save_params(session, params)
    # L'historique garde les blocs EXAM / SECTION : une demande de modification les renverra à jour.
    await _record_batch_exchange(session, prompt, render_with_structure(result.normalized_raw, structure), db)
    logger.info(
        "AI reproduce done (session_id=%s, questions=%s, sections=%s)",
        session.id,
        result.accepted_count,
        len((structure or {}).get("sections") or []),
    )


def _merge_instructions(current: str | None, added: str) -> str | None:
    existing = (current or "").strip()
    new = added.strip()
    if not new or new in existing:
        return existing or None
    return f"{existing}\n\n{new}" if existing else new


def _apply_exam_fields(exam: Exam, structure: dict) -> None:
    exam.description = _merge_instructions(exam.description, structure.get("instructions") or "")
    cap = structure.get("score_cap")
    if cap and cap > 0:
        exam.score_cap = float(cap)
    duration = structure.get("duration_minutes")
    if duration and 1 <= duration <= _MAX_DURATION_MINUTES:
        exam.duration_minutes = int(duration)


def _section_title(spec: dict) -> str:
    return (spec.get("title") or "").strip()[:255] or "חלק"


def _required(spec: dict, total: int) -> int | None:
    """« N sur M » n'a de sens que si la partie contient plus de N questions."""
    required = spec.get("required_count")
    return required if required and required < total else None


async def _create_section(exam_id: int, spec: dict, imported: int, db: AsyncSession) -> ExamSection:
    body = ExamSectionBody(
        title=_section_title(spec),
        instructions=spec.get("instructions") or None,
        required_count=_required(spec, imported),
    )
    return await add_section(exam_id, body, db)


async def _reuse_section(section: ExamSection, spec: dict, imported: int, db: AsyncSession) -> ExamSection:
    """Partie déjà présente (même titre) : on la complète au lieu d'en créer une seconde."""
    existing = await db.scalar(select(func.count()).select_from(Question).where(Question.section_id == section.id))
    if not (section.instructions or "").strip():
        section.instructions = spec.get("instructions") or None
    if section.required_count is None:
        section.required_count = _required(spec, (existing or 0) + imported)
    return section


async def apply_structure(
    exam: Exam,
    structure: dict | None,
    q_nums: list[int | None] | None,
    count: int,
    db: AsyncSession,
) -> list[int | None]:
    """Crée les parties, pose consigne / plafond / durée ; renvoie la partie de chaque question importée."""
    if not structure or not q_nums or len(q_nums) != count:
        return [None] * count
    present = {n for n in q_nums if n is not None}
    section_by_q: dict[int, int] = {}
    by_title = {s.title.strip(): s for s in await list_sections(exam.id, db)}
    for spec in structure.get("sections") or []:
        numbers = [n for n in spec.get("q_nums") or [] if n in present]
        if not numbers:
            continue
        known = by_title.get(_section_title(spec))
        if known:
            section = await _reuse_section(known, spec, len(numbers), db)
        else:
            section = await _create_section(exam.id, spec, len(numbers), db)
            by_title[section.title.strip()] = section
        section_by_q.update({n: section.id for n in numbers})
    _apply_exam_fields(exam, structure)
    return [section_by_q.get(n) if n is not None else None for n in q_nums]
