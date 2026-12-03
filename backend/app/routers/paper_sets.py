"""Tirages de versions papier : création, liste, téléchargement des sujets et corrigés."""

from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from app.database import get_db
from app.dependencies import require_roles
from app.models.enums import UserRole
from app.models.exam import Exam
from app.models.paper_set import ExamPaperSet
from app.models.user import User
from app.routers.exams import _get_teacher_exam
from app.schemas.pdf_header import PaperSetCreateBody, PaperSetResponse, PaperVersionResponse
from app.services.exam_kind import is_task
from app.services.exam_pdf import _ascii_filename_fallback
from app.services.paper_draw import content_hash
from app.services.paper_sets import (
    create_paper_set,
    list_paper_sets,
    load_paper_set,
    load_questions,
    paper_set_download,
)
from app.services.pdf_header import course_name_for

router = APIRouter(tags=["paper-sets"])
_teacher = require_roles(UserRole.TEACHER, UserRole.ADMIN)


def _response(paper_set: ExamPaperSet, current_hash: str) -> PaperSetResponse:
    return PaperSetResponse(
        id=paper_set.id,
        exam_id=paper_set.exam_id,
        created_at=paper_set.created_at,
        version_count=paper_set.version_count,
        shuffle_questions=paper_set.shuffle_questions,
        shuffle_options=paper_set.shuffle_options,
        answer_sheet=paper_set.answer_sheet,
        color=paper_set.color,
        title=str((paper_set.header_snapshot or {}).get("title") or ""),
        exam_changed=paper_set.content_hash != current_hash,
        versions=[PaperVersionResponse(id=v.id, label=v.label, public_code=v.public_code) for v in paper_set.versions],
    )


async def _exam_for_sets(exam_id: int, user: User, db: AsyncSession) -> Exam:
    exam = await _get_teacher_exam(exam_id, user, db)
    if is_task(exam):
        raise HTTPException(status_code=400, detail="אין גרסאות למשימה")
    return exam


@router.post("/exams/{exam_id}/paper-sets", response_model=PaperSetResponse)
async def post_paper_set(
    exam_id: int,
    body: PaperSetCreateBody,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_teacher),
):
    exam = await _exam_for_sets(exam_id, user, db)
    paper_set = await create_paper_set(
        exam,
        user,
        version_count=body.version_count,
        shuffle_questions=body.shuffle_questions,
        shuffle_options=body.shuffle_options,
        answer_sheet=body.answer_sheet,
        color=body.color,
        header=body.header,
        db=db,
    )
    return _response(paper_set, paper_set.content_hash)


@router.get("/exams/{exam_id}/paper-sets", response_model=list[PaperSetResponse])
async def get_paper_sets(
    exam_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_teacher),
):
    exam = await _exam_for_sets(exam_id, user, db)
    current = content_hash(await load_questions(exam.id, db))
    return [_response(s, current) for s in await list_paper_sets(exam.id, db)]


@router.get("/paper-sets/{set_id}/download")
async def download_paper_set(
    set_id: int,
    kind: Literal["students", "teacher", "answer_key"] = Query(default="students"),
    format: Literal["merged", "zip"] = Query(default="merged"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_teacher),
):
    paper_set = await load_paper_set(set_id, db)
    exam = await _exam_for_sets(paper_set.exam_id, user, db)
    try:
        content, media_type, filename = await paper_set_download(
            exam, paper_set, kind=kind, fmt=format, course_name=await course_name_for(exam, db), db=db
        )
    except FileNotFoundError:
        raise HTTPException(status_code=503, detail="לא ניתן ליצור PDF — חסרה גופן במערכת") from None
    fallback = _ascii_filename_fallback(filename.rsplit(".", 1)[0], exam.id).rsplit(".", 1)[0]
    extension = filename.rsplit(".", 1)[1]
    disposition = f'attachment; filename="{fallback}.{extension}"; filename*=UTF-8\'\'{quote(filename, safe="")}'
    return Response(content=content, media_type=media_type, headers={"Content-Disposition": disposition})
