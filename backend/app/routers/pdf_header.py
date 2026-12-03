"""Entête des PDF d'examen : modèle de l'enseignant (avec logo) et champs propres à un examen."""

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import require_roles
from app.models.enums import UserRole
from app.models.user import User
from app.routers.exams import _get_teacher_exam
from app.schemas.pdf_header import (
    ExamPdfHeaderResponse,
    PdfHeaderOverrides,
    PdfHeaderTemplateBody,
    PdfHeaderTemplateResponse,
)
from app.services.paper_draw import is_qcm
from app.services.paper_sets import load_questions
from app.services.question_media import media_type_for
from app.services.pdf_header import (
    apply_overrides,
    course_name_for,
    delete_logo,
    exam_header_defaults,
    exam_overrides,
    load_template,
    logo_file,
    save_template,
    store_overrides,
    template_response,
    upload_logo,
)

router = APIRouter(tags=["pdf-header"])
_any_author = require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)


@router.get("/teachers/me/pdf-header", response_model=PdfHeaderTemplateResponse)
async def get_my_pdf_header(db: AsyncSession = Depends(get_db), user: User = Depends(_any_author)):
    return template_response(await load_template(user.id, db), user)


@router.put("/teachers/me/pdf-header", response_model=PdfHeaderTemplateResponse)
async def put_my_pdf_header(
    body: PdfHeaderTemplateBody,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_any_author),
):
    template = await save_template(user, body, db)
    await db.commit()
    return template_response(template, user)


@router.post("/teachers/me/pdf-header/logo", response_model=PdfHeaderTemplateResponse)
async def post_my_pdf_logo(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_any_author),
):
    template = await upload_logo(user, file, db)
    return template_response(template, user)


@router.delete("/teachers/me/pdf-header/logo", response_model=PdfHeaderTemplateResponse)
async def delete_my_pdf_logo(db: AsyncSession = Depends(get_db), user: User = Depends(_any_author)):
    template = await delete_logo(user, db)
    return template_response(template, user)


@router.get("/teachers/me/pdf-header/logo/{filename}")
async def get_my_pdf_logo(filename: str, user: User = Depends(_any_author)):
    return FileResponse(logo_file(user.id, filename), media_type=media_type_for(filename))


async def _exam_header(exam_id: int, user: User, db: AsyncSession) -> ExamPdfHeaderResponse:
    exam = await _get_teacher_exam(exam_id, user, db)
    template = template_response(await load_template(user.id, db), user)
    defaults = exam_header_defaults(exam, await course_name_for(exam, db), template)
    questions = await load_questions(exam.id, db)
    return ExamPdfHeaderResponse(
        template=template,
        defaults=defaults,
        overrides=exam_overrides(exam),
        logo_url=template.logo_url,
        shuffle_questions=bool(exam.shuffle_questions),
        shuffle_options=bool(exam.shuffle_options),
        has_qcm=any(is_qcm(q) for q in questions),
    )


@router.get("/exams/{exam_id}/pdf-header", response_model=ExamPdfHeaderResponse)
async def get_exam_pdf_header(
    exam_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_any_author),
):
    return await _exam_header(exam_id, user, db)


@router.put("/exams/{exam_id}/pdf-header", response_model=ExamPdfHeaderResponse)
async def put_exam_pdf_header(
    exam_id: int,
    body: PdfHeaderOverrides,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_any_author),
):
    """Enregistre les champs modifiés pour cet examen ; le modèle de l'enseignant n'est pas touché."""
    exam = await _get_teacher_exam(exam_id, user, db)
    store_overrides(exam, body)
    await db.commit()
    return await _exam_header(exam_id, user, db)

