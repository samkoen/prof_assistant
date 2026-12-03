"""Tirages de versions papier : création, liste, sujets / corrigés à télécharger (PDF regroupé ou ZIP)."""

from __future__ import annotations

import random
import re
import zipfile
from io import BytesIO
from pathlib import Path

from fastapi import HTTPException
from pypdf import PdfReader, PdfWriter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.exam import Exam, Question
from app.models.paper_set import ExamPaperSet, ExamPaperVersion
from app.models.user import User
from app.schemas.pdf_header import PdfHeaderFields
from app.services import exam_pdf
from app.services.answer_sheet import SHEET_LAYOUT_VERSION, build_answer_sheets, sheet_rows
from app.services.exam_pdf import (
    PALETTE_BW,
    PdfLayout,
    _create_pdf,
    _layout_for_exam,
    _write_text,
    build_exam_pdf_bytes,
)
from app.services.exam_sections import list_sections
from app.services.paper_draw import (
    NotEnoughVariety,
    answer_key,
    content_hash,
    draw_versions,
    new_public_code,
)
from app.services.pdf_header import logo_path, resolve_exam_header

KINDS = ("students", "teacher", "answer_key")
FORMATS = ("merged", "zip")


async def load_questions(exam_id: int, db: AsyncSession) -> list[Question]:
    rows = await db.execute(
        select(Question)
        .options(selectinload(Question.options))
        .where(Question.exam_id == exam_id)
        .order_by(Question.order_index, Question.id)
    )
    return list(rows.scalars().all())


async def create_paper_set(
    exam: Exam,
    user: User,
    *,
    version_count: int,
    shuffle_questions: bool,
    shuffle_options: bool,
    answer_sheet: bool,
    color: bool,
    header: PdfHeaderFields | None,
    db: AsyncSession,
) -> ExamPaperSet:
    questions = await load_questions(exam.id, db)
    if not questions:
        raise HTTPException(status_code=400, detail="אין שאלות במטלה")
    sections = await list_sections(exam.id, db)
    stored_header, _ = await resolve_exam_header(exam, user, db)
    header = header or stored_header
    seed = random.SystemRandom().randrange(1, 2**62)
    try:
        draws = draw_versions(
            questions, sections, seed=seed, count=version_count,
            shuffle_questions=shuffle_questions, shuffle_options=shuffle_options,
        )
    except NotEnoughVariety:
        raise HTTPException(
            status_code=400,
            detail=f"אין מספיק שאלות או תשובות לערבוב כדי ליצור {version_count} גרסאות שונות",
        ) from None
    by_id = {q.id: q for q in questions}
    template_logo = (await _template_logo_url(user, db)) if header.show_logo else None
    paper_set = ExamPaperSet(
        exam_id=exam.id,
        created_by_id=user.id,
        version_count=version_count,
        seed=seed,
        shuffle_questions=shuffle_questions,
        shuffle_options=shuffle_options,
        answer_sheet=answer_sheet,
        color=color,
        rtl=_layout_for_exam(exam, questions).rtl,
        header_snapshot={**header.model_dump(), "logo_url": template_logo},
        sheet_layout_version=SHEET_LAYOUT_VERSION,
        content_hash=content_hash(questions),
    )
    db.add(paper_set)
    await db.flush()
    for draw in draws:
        db.add(
            ExamPaperVersion(
                set_id=paper_set.id,
                label=draw.label,
                public_code=await _unique_public_code(db),
                question_order=draw.question_order,
                option_orders=draw.option_orders,
                answer_key=answer_key(by_id, draw),
            )
        )
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="נסו שוב") from None
    return await load_paper_set(paper_set.id, db)


async def _template_logo_url(user: User, db: AsyncSession) -> str | None:
    from app.services.pdf_header import load_template

    template = await load_template(user.id, db)
    return template.logo_url if template else None


async def _unique_public_code(db: AsyncSession) -> str:
    for _ in range(10):
        code = new_public_code()
        taken = await db.scalar(select(ExamPaperVersion.id).where(ExamPaperVersion.public_code == code))
        if taken is None:
            return code
    raise HTTPException(status_code=503, detail="נסו שוב")


async def load_paper_set(set_id: int, db: AsyncSession) -> ExamPaperSet:
    row = await db.execute(
        select(ExamPaperSet).options(selectinload(ExamPaperSet.versions)).where(ExamPaperSet.id == set_id)
    )
    paper_set = row.scalar_one_or_none()
    if paper_set is None:
        raise HTTPException(status_code=404, detail="ההדפסה לא נמצאה")
    return paper_set


async def list_paper_sets(exam_id: int, db: AsyncSession) -> list[ExamPaperSet]:
    rows = await db.execute(
        select(ExamPaperSet)
        .options(selectinload(ExamPaperSet.versions))
        .where(ExamPaperSet.exam_id == exam_id)
        .order_by(ExamPaperSet.created_at.desc(), ExamPaperSet.id.desc())
    )
    return list(rows.scalars().all())


# --- Fichiers -------------------------------------------------------------------------------


def _merge(parts: list[bytes]) -> bytes:
    writer = PdfWriter()
    for part in parts:
        writer.append(PdfReader(BytesIO(part)))
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def _set_header(paper_set: ExamPaperSet) -> tuple[PdfHeaderFields, Path | None]:
    data = dict(paper_set.header_snapshot or {})
    logo_url = data.pop("logo_url", None)
    header = PdfHeaderFields(**data)
    logo = logo_path(paper_set.created_by_id, logo_url) if header.show_logo else None
    return header, logo


def version_pdf(
    exam: Exam,
    questions: list[Question],
    sections,
    course_name: str,
    paper_set: ExamPaperSet,
    version: ExamPaperVersion,
    *,
    include_answers: bool,
) -> bytes:
    """Sujet d'une version ; la feuille de réponses est ajoutée en dernière page (sujet élève)."""
    header, logo = _set_header(paper_set)
    body = build_exam_pdf_bytes(
        exam,
        questions,
        course_name,
        include_answers=include_answers,
        sections=sections,
        header=header,
        color=paper_set.color,
        logo=logo,
        question_order=version.question_order,
        option_orders=version.option_orders,
        version_label=version.label if paper_set.version_count > 1 else None,
    )
    if include_answers or not paper_set.answer_sheet:
        return body
    layout = PdfLayout(lang=_layout_for_exam(exam, questions).lang, rtl=paper_set.rtl)
    sheets = build_answer_sheets(
        layout=layout,
        title=header.title,
        label=version.label,
        public_code=version.public_code,
        rows=sheet_rows(version.question_order, version.option_orders, version.answer_key),
    )
    return _merge([body, sheets]) if sheets else body


_KEY_TEXT = {
    "he": ("מפתח תשובות", "גרסה {v}", ("שאלה", "תשובה", "נקודות"), "שאלה פתוחה"),
    "fr": ("Corrigé", "Version {v}", ("Question", "Réponse", "Points"), "Question ouverte"),
    "ru": ("Ключ ответов", "Вариант {v}", ("Вопрос", "Ответ", "Баллы"), "Открытый вопрос"),
    "en": ("Answer key", "Version {v}", ("Question", "Answer", "Points"), "Open question"),
}


def answer_key_pdf(exam: Exam, questions: list[Question], paper_set: ExamPaperSet) -> bytes:
    """Grille compacte numéro → lettre(s), une page par version."""
    base = _layout_for_exam(exam, questions)
    layout = PdfLayout(lang=base.lang, rtl=paper_set.rtl)
    title, version_word, columns, open_label = _KEY_TEXT.get(layout.lang, _KEY_TEXT["en"])
    header, _ = _set_header(paper_set)
    by_id = {q.id: q for q in questions}
    pdf = _create_pdf(layout, PALETTE_BW)
    rich = exam_pdf._rich(pdf)
    style = exam_pdf._text_style(10, 6, "", exam_pdf.TEXT_COLOR)
    for version in paper_set.versions:
        pdf.add_page()
        _write_text(pdf, f"{title} — {version_word.format(v=version.label)}", layout, size=15, h=9, style="B")
        _write_text(pdf, header.title, layout, size=10, h=6)
        pdf.ln(2)
        rows = [list(columns)]
        for number, qid in enumerate(version.question_order, start=1):
            key = version.answer_key.get(str(qid))
            question = by_id.get(qid)
            if key is None:
                points = f"{question.points:g}" if question else ""
                rows.append([str(number), open_label, points])
                continue
            order = version.option_orders.get(str(qid), [])
            positions = sorted(order.index(o) for o in key["correct"] if o in order)
            letters = [exam_pdf._option_label(p, layout) for p in positions]
            rows.append([str(number), ", ".join(letters) or "—", f"{key['points']:g}"])
        x, width = exam_pdf._text_box(pdf, 0, layout.rtl)
        rich.table(rows, x=x, width=width, rtl=layout.rtl, style=style)
    out = BytesIO()
    pdf.output(out)
    return out.getvalue()


def _safe_name(title: str) -> str:
    base = re.sub(r'[\r\n"/\\?*:|<>]', "", (title or "").strip())[:80]
    return base or "exam"


async def paper_set_download(
    exam: Exam, paper_set: ExamPaperSet, *, kind: str, fmt: str, course_name: str, db: AsyncSession
) -> tuple[bytes, str, str]:
    """(contenu, type MIME, nom de fichier)."""
    questions = await load_questions(exam.id, db)
    if not questions:
        raise HTTPException(status_code=400, detail="אין שאלות במטלה")
    header, _ = _set_header(paper_set)
    name = _safe_name(header.title)
    if kind == "answer_key":
        return answer_key_pdf(exam, questions, paper_set), "application/pdf", f"{name}_answer_key.pdf"
    sections = await list_sections(exam.id, db)
    suffix = "_teacher" if kind == "teacher" else ""
    files = [
        (
            f"{name}_{v.label}{suffix}.pdf",
            version_pdf(exam, questions, sections, course_name, paper_set, v, include_answers=kind == "teacher"),
        )
        for v in paper_set.versions
    ]
    if fmt == "zip":
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
            for filename, data in files:
                archive.writestr(filename, data)
        return buf.getvalue(), "application/zip", f"{name}{suffix}.zip"
    merged = files[0][1] if len(files) == 1 else _merge([data for _, data in files])
    return merged, "application/pdf", f"{name}{suffix}.pdf"
