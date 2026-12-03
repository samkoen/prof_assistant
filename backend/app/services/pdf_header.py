"""Entête des PDF d'examen : modèle de l'enseignant, champs propres à l'examen, logo."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.course import CourseCatalog
from app.models.exam import Exam
from app.models.pdf_header import PdfHeaderTemplate
from app.models.user import User
from app.schemas.pdf_header import (
    PdfHeaderFields,
    PdfHeaderOverrides,
    PdfHeaderTemplateBody,
    PdfHeaderTemplateResponse,
    PdfStudentFields,
)
from app.services.question_media import safe_filename, validate_image_upload

LOGO_URL_PREFIX = "/api/teachers/me/pdf-header/logo/"


async def load_template(user_id: int, db: AsyncSession) -> PdfHeaderTemplate | None:
    row = await db.execute(select(PdfHeaderTemplate).where(PdfHeaderTemplate.teacher_id == user_id))
    return row.scalar_one_or_none()


def template_response(template: PdfHeaderTemplate | None, user: User) -> PdfHeaderTemplateResponse:
    """Modèle enregistré ; sans modèle, le nom de l'enseignant est celui du compte."""
    if template is None:
        return PdfHeaderTemplateResponse(teacher_name=user.full_name or "")
    return PdfHeaderTemplateResponse(
        institution_name=template.institution_name or "",
        teacher_name=template.teacher_name or "",
        instructions=template.instructions or "",
        allowed_material=template.allowed_material or "",
        student_fields=PdfStudentFields(**(template.student_fields or {})),
        logo_url=template.logo_url,
    )


async def save_template(user: User, body: PdfHeaderTemplateBody, db: AsyncSession) -> PdfHeaderTemplate:
    template = await load_template(user.id, db)
    if template is None:
        template = PdfHeaderTemplate(teacher_id=user.id)
        db.add(template)
    template.institution_name = body.institution_name.strip()
    template.teacher_name = body.teacher_name.strip()
    template.instructions = body.instructions.strip()
    template.allowed_material = body.allowed_material.strip()
    template.student_fields = body.student_fields.model_dump()
    await db.flush()
    return template


def exam_header_defaults(
    exam: Exam, course_name: str, template: PdfHeaderTemplateResponse
) -> PdfHeaderFields:
    """Entête d'un examen sans modification propre : modèle + titre, cours, classe, durée."""
    return PdfHeaderFields(
        **template.model_dump(exclude={"logo_url"}),
        title=exam.title or "—",
        course_name=course_name,
        class_name=exam.scope_group_name or "",
        duration_minutes=exam.duration_minutes,
    )


def exam_overrides(exam: Exam) -> PdfHeaderOverrides:
    try:
        return PdfHeaderOverrides(**(exam.pdf_header_overrides or {}))
    except ValueError:
        return PdfHeaderOverrides()


def apply_overrides(defaults: PdfHeaderFields, overrides: PdfHeaderOverrides) -> PdfHeaderFields:
    changed = overrides.model_dump(exclude_none=True)
    return defaults.model_copy(update={**changed, **_student_fields(changed)})


def _student_fields(changed: dict) -> dict:
    if "student_fields" not in changed:
        return {}
    return {"student_fields": PdfStudentFields(**changed["student_fields"])}


def store_overrides(exam: Exam, overrides: PdfHeaderOverrides) -> None:
    data = overrides.model_dump(exclude_none=True)
    exam.pdf_header_overrides = data or None


async def course_name_for(exam: Exam, db: AsyncSession) -> str:
    catalog = await db.get(CourseCatalog, exam.catalog_course_id)
    return catalog.name if catalog else ""


async def resolve_exam_header(exam: Exam, user: User, db: AsyncSession) -> tuple[PdfHeaderFields, Path | None]:
    """Entête enregistrée d'un examen (modèle + champs propres) et fichier du logo du modèle."""
    template = template_response(await load_template(user.id, db), user)
    defaults = exam_header_defaults(exam, await course_name_for(exam, db), template)
    return apply_overrides(defaults, exam_overrides(exam)), logo_path(user.id, template.logo_url)


async def template_logo(user: User, db: AsyncSession) -> Path | None:
    template = await load_template(user.id, db)
    return logo_path(user.id, template.logo_url if template else None)


# --- Logo ---------------------------------------------------------------------------------


def _logo_dir(user_id: int) -> Path:
    path = Path(settings.question_images_dir) / "pdf_logos" / str(user_id)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=503, detail="אחסון תמונות לא זמין בשרת") from exc
    return path


def logo_path(user_id: int, logo_url: str | None) -> Path | None:
    """Fichier du logo de l'enseignant ; None si absent ou introuvable."""
    if not logo_url or not logo_url.startswith(LOGO_URL_PREFIX):
        return None
    name = logo_url[len(LOGO_URL_PREFIX):]
    if not name or ".." in name or "/" in name or "\\" in name:
        return None
    path = _logo_dir(user_id) / name
    return path if path.is_file() else None


def logo_file(user_id: int, filename: str) -> Path:
    path = _logo_dir(user_id) / safe_filename(filename)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="תמונה לא נמצאה")
    return path


async def upload_logo(user: User, file: UploadFile, db: AsyncSession) -> PdfHeaderTemplate:
    """Enregistre le nouveau logo (commit compris) ; l'ancien fichier n'est effacé qu'après le commit."""
    # Lu avant toute écriture en base : après un rollback, `user` est expiré et ne se relit plus en async.
    user_id = user.id
    raw = await file.read()
    suffix = validate_image_upload(file.filename or "", len(raw))
    name = f"{uuid.uuid4().hex}{suffix}"
    new_url = f"{LOGO_URL_PREFIX}{name}"
    try:
        (_logo_dir(user_id) / name).write_bytes(raw)
    except OSError as exc:
        raise HTTPException(status_code=503, detail="שמירת התמונה נכשלה") from exc
    try:
        template = await _set_logo_url(user, new_url, db)
    except Exception:
        _remove_logo_file(user_id, new_url)
        raise
    return template


async def delete_logo(user: User, db: AsyncSession) -> PdfHeaderTemplate:
    """Retire le logo du modèle (commit compris), puis efface son fichier."""
    return await _set_logo_url(user, None, db)


async def _set_logo_url(user: User, logo_url: str | None, db: AsyncSession) -> PdfHeaderTemplate:
    """Change le logo du modèle et commite ; l'ancien fichier n'est effacé qu'une fois le commit réussi,
    sinon un rollback ramènerait une adresse dont le fichier n'existe plus."""
    user_id = user.id
    template = await _template_for_update(user, db)
    old_url = template.logo_url
    template.logo_url = logo_url
    try:
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    if old_url and old_url != logo_url:
        _remove_logo_file(user_id, old_url)
    return template


async def _template_for_update(user: User, db: AsyncSession) -> PdfHeaderTemplate:
    template = await load_template(user.id, db)
    if template is None:
        template = PdfHeaderTemplate(
            teacher_id=user.id,
            institution_name="",
            teacher_name=user.full_name or "",
            instructions="",
            allowed_material="",
            student_fields=PdfStudentFields().model_dump(),
        )
        db.add(template)
    return template


def _remove_logo_file(user_id: int, logo_url: str | None) -> None:
    path = logo_path(user_id, logo_url)
    if path is not None:
        try:
            path.unlink()
        except OSError:
            pass
