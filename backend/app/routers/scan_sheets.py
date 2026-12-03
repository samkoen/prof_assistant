"""Scan des feuilles de réponses : géométrie pour le lecteur du navigateur, envoi, revue, validation."""

import json

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from app.database import get_db
from app.dependencies import require_roles
from app.models.enums import UserRole
from app.models.exam import Exam, StudentExamAttempt
from app.models.scan_sheet import ExamScanSheet
from app.models.user import User
from app.routers.exams import _get_teacher_exam
from app.schemas.scan_sheets import (
    OpenQuestionInfo,
    OpenScoresBody,
    PaperGradeRow,
    PaperGradesResponse,
    ScanSessionStudents,
    ScanSheetResponse,
    ScanSheetUpdate,
    ScanStudent,
    ScanUploadData,
)
from app.services import scan_sheets as scans
from app.services.exam_kind import is_task

router = APIRouter(tags=["scan-sheets"])
_teacher = require_roles(UserRole.TEACHER, UserRole.ADMIN)


def _response(scan: ExamScanSheet) -> ScanSheetResponse:
    return ScanSheetResponse(
        id=scan.id,
        exam_id=scan.exam_id,
        version_id=scan.version_id,
        version_label=scan.version.label,
        public_code=scan.version.public_code,
        sheet_no=scan.sheet_no,
        created_at=scan.created_at,
        status=scans.scan_status(scan),
        student_id=scan.student_id,
        exam_session_id=scan.exam_session_id,
        detected=scan.detected or {},
        answers=scan.answers or {},
        flags=scan.flags or {},
        fill=scan.fill or {},
        attempt_id=scan.attempt_id,
        validated_at=scan.validated_at,
        image_url=f"/api/scan-sheets/{scan.id}/image",
    )


async def _exam(exam_id: int, user: User, db: AsyncSession) -> Exam:
    exam = await _get_teacher_exam(exam_id, user, db)
    if is_task(exam):
        raise HTTPException(status_code=400, detail="אין גיליונות למשימה")
    return exam


async def _sheet(sheet_id: int, user: User, db: AsyncSession) -> ExamScanSheet:
    scan = await scans.load_scan_sheet(sheet_id, db)
    await _exam(scan.exam_id, user, db)
    return scan


@router.get("/exams/{exam_id}/scan-layout")
async def get_scan_layout(exam_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(_teacher)):
    exam = await _exam(exam_id, user, db)
    return scans.scan_layout(await scans.exam_versions(exam.id, db))


@router.get("/exams/{exam_id}/scan-students", response_model=list[ScanSessionStudents])
async def get_scan_students(exam_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(_teacher)):
    exam = await _exam(exam_id, user, db)
    sessions = await scans.teacher_sessions(exam, user, db)
    students = await scans.session_students([s.id for s in sessions], db)
    return [
        ScanSessionStudents(
            session_id=s.id,
            label=scans.offering_label(s.offering),
            grading_locked=bool(s.grading_locked),
            students=[
                ScanStudent(id=u.id, name=u.full_name, student_number=u.student_id) for u in students[s.id]
            ],
        )
        for s in sessions
    ]


@router.get("/exams/{exam_id}/scan-sheets", response_model=list[ScanSheetResponse])
async def get_scan_sheets(exam_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(_teacher)):
    exam = await _exam(exam_id, user, db)
    return [_response(s) for s in await scans.list_scan_sheets(exam.id, db)]


@router.post("/exams/{exam_id}/scan-sheets", response_model=ScanSheetResponse)
async def post_scan_sheet(
    exam_id: int,
    image: UploadFile = File(...),
    data: str = Form(...),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_teacher),
):
    exam = await _exam(exam_id, user, db)
    try:
        payload = ScanUploadData.model_validate(json.loads(data))
    except (ValueError, ValidationError):
        raise HTTPException(status_code=400, detail="נתוני הסריקה לא תקינים") from None
    content = await image.read(scans.MAX_IMAGE_BYTES + 1)
    scan = await scans.create_scan_sheet(
        exam,
        user,
        public_code=payload.public_code,
        sheet_no=payload.sheet_no,
        marks={k: v.model_dump() for k, v in payload.marks.items()},
        image=content,
        content_type=image.content_type or "",
        db=db,
    )
    return _response(scan)


@router.get("/scan-sheets/{sheet_id}/image")
async def get_scan_image(sheet_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(_teacher)):
    await _sheet(sheet_id, user, db)
    image = await scans.scan_image(sheet_id, db)
    return Response(
        content=image.content,
        media_type=image.content_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.patch("/scan-sheets/{sheet_id}", response_model=ScanSheetResponse)
async def patch_scan_sheet(
    sheet_id: int,
    body: ScanSheetUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_teacher),
):
    scan = await _sheet(sheet_id, user, db)
    fields = body.model_fields_set
    if ("student_id" in fields) != ("exam_session_id" in fields):
        raise HTTPException(status_code=400, detail="יש לשלוח תלמיד וקבוצה יחד")
    scan = await scans.update_scan_sheet(
        scan,
        user,
        answers=body.answers,
        student_id=body.student_id,
        session_id=body.exam_session_id,
        set_student="student_id" in fields or "exam_session_id" in fields,
        db=db,
    )
    return _response(scan)


@router.post("/scan-sheets/{sheet_id}/validate", response_model=ScanSheetResponse)
async def validate_scan_sheet(sheet_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(_teacher)):
    scan = await _sheet(sheet_id, user, db)
    return _response(await scans.validate_scan_sheet(scan, db))


@router.delete("/scan-sheets/{sheet_id}", status_code=204)
async def delete_scan_sheet(sheet_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(_teacher)):
    """Retire la feuille et son image ; une note déjà validée reste sur la copie de l'élève."""
    scan = await _sheet(sheet_id, user, db)
    await scans.delete_scan_rows([scan.id], db)
    await db.commit()


def _grade_row(attempt: StudentExamAttempt, name: str) -> PaperGradeRow:
    return PaperGradeRow(
        attempt_id=attempt.id,
        student_id=attempt.student_id,
        student_name=name,
        exam_session_id=attempt.exam_session_id,
        score=attempt.score,
        max_score=attempt.max_score,
        open_scores={
            str(e.question_id): e.suggested_score for e in attempt.open_evaluations if not e.for_practice
        },
    )


async def _names(student_ids: list[int], db: AsyncSession) -> dict[int, str]:
    if not student_ids:
        return {}
    rows = await db.execute(select(User.id, User.full_name).where(User.id.in_(student_ids)))
    return {uid: name for uid, name in rows.all()}


@router.get("/exams/{exam_id}/paper-grades", response_model=PaperGradesResponse)
async def get_paper_grades(exam_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(_teacher)):
    exam = await _exam(exam_id, user, db)
    attempts = await scans.paper_attempts(exam.id, db)
    names = await _names([a.student_id for a in attempts], db)
    rows = sorted((_grade_row(a, names.get(a.student_id, "")) for a in attempts), key=lambda r: r.student_name)
    questions = [
        OpenQuestionInfo(id=q.id, text=q.text or "", points=float(q.points or 0))
        for q in await scans.open_questions(exam.id, db)
    ]
    return PaperGradesResponse(open_questions=questions, rows=rows)


@router.put("/attempts/{attempt_id}/paper-open-scores", response_model=PaperGradeRow)
async def put_paper_open_scores(
    attempt_id: int,
    body: OpenScoresBody,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(_teacher),
):
    """Points des questions ouvertes d'une copie papier (validée depuis un scan)."""
    exam_id = (
        await db.execute(select(ExamScanSheet.exam_id).where(ExamScanSheet.attempt_id == attempt_id).limit(1))
    ).scalar_one_or_none()
    if exam_id is None:
        raise HTTPException(status_code=404, detail="אין גיליון סרוק לתלמיד")
    await _exam(exam_id, user, db)
    await scans.set_open_scores(await db.get(StudentExamAttempt, attempt_id), exam_id, body.scores, db)
    attempt = next(a for a in await scans.paper_attempts(exam_id, db) if a.id == attempt_id)
    names = await _names([attempt.student_id], db)
    return _grade_row(attempt, names.get(attempt.student_id, ""))
