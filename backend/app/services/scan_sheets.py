"""Feuilles de réponses scannées (phase 3) : géométrie pour le lecteur, lecture des cases, validation.

L'image est analysée dans le navigateur de l'enseignant ; le serveur reçoit, pour chaque case,
son taux de remplissage (`fill`) et celui des bandes au-dessus et au-dessous (`ring`, une case
entourée pour annuler), puis décide ici de ce qui est coché et de ce qui reste à vérifier.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.course import CourseEnrollment, CourseOffering
from app.models.enums import EnrollmentStatus, QuestionType, UserRole
from app.models.exam import Answer, Exam, ExamSession, OpenAnswerEvaluation, Question, StudentExamAttempt
from app.models.paper_set import ExamPaperSet, ExamPaperVersion
from app.models.scan_sheet import ExamScanImage, ExamScanSheet
from app.models.user import User
from app.services import answer_sheet as sheet
from app.services.offering_access import offering_managed_by_clause
from app.services.open_answer_evaluation import recalculate_attempt_score
from app.services.scoring import clamp_open_score

# Taux de pixels sombres à l'intérieur d'une case (bord imprimé exclu).
FILLED = 0.40
EMPTY = 0.15
# Bandes au-dessus et au-dessous de la case : au-delà, la case a probablement été entourée.
RING = 0.12

FLAG_DOUBTFUL = "doubtful"  # case à moitié remplie
FLAG_SEVERAL = "several"  # plusieurs cases pour une question à réponse unique
FLAG_CIRCLED = "circled"  # case entourée (annulation)
FLAG_UNREAD = "unread"  # lecture absente ou incomplète pour cette question

MAX_IMAGE_BYTES = 2 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
OPEN_TYPES = {QuestionType.OPEN, "open"}

_ERR_NOT_FOUND = "הגיליון לא נמצא"
_ERR_OTHER_EXAM = "הגיליון שייך למבחן אחר"
_ERR_UNKNOWN_CODE = "קוד הגיליון לא מוכר"


# --- Lecture des cases (fonctions pures) -------------------------------------------------------


@dataclass(frozen=True)
class RowReading:
    positions: list[int]  # cases retenues comme cochées (0 = première case imprimée)
    flag: str | None


def read_row(fill: list[float], ring: list[float] | None, *, multiple: bool, option_count: int) -> RowReading:
    """Cases cochées d'une ligne, et la raison de la faire vérifier par l'enseignant le cas échéant."""
    if len(fill) != option_count:
        return RowReading([], FLAG_UNREAD)
    ring = ring if ring and len(ring) == option_count else [0.0] * option_count
    filled = [i for i, value in enumerate(fill) if value >= FILLED]
    if any(value >= RING for value in ring):
        return RowReading(filled, FLAG_CIRCLED)
    if any(EMPTY < value < FILLED for value in fill):
        return RowReading(filled, FLAG_DOUBTFUL)
    if not multiple and len(filled) > 1:
        return RowReading(filled, FLAG_SEVERAL)
    return RowReading(filled, None)


# --- Géométrie envoyée au lecteur ---------------------------------------------------------------


@dataclass(frozen=True)
class SheetQuestion:
    question_id: int
    number: int
    multiple: bool
    option_ids: list[int]
    boxes: list[sheet.Box]


def version_sheets(version: ExamPaperVersion, *, rtl: bool, layout_version: int) -> dict[int, list[SheetQuestion]]:
    """{sheet_no: questions de la feuille}, mêmes positions que le PDF imprimé."""
    rows = sheet.sheet_rows(version.question_order, version.option_orders, version.answer_key)
    qids = [qid for qid in version.question_order if version.option_orders.get(str(qid))]
    pages = sheet.layout_sheets(rows, rtl=rtl, layout_version=layout_version)
    result: dict[int, list[SheetQuestion]] = {}
    index = 0
    for page in pages:
        items = []
        for placed in page.rows:
            qid = qids[index]
            index += 1
            items.append(
                SheetQuestion(
                    question_id=qid,
                    number=placed.row.number,
                    multiple=placed.row.multiple,
                    option_ids=list(version.option_orders[str(qid)]),
                    boxes=list(placed.boxes),
                )
            )
        result[page.sheet_no] = items
    return result


def _sheet_questions(version: ExamPaperVersion, sheet_no: int) -> list[SheetQuestion]:
    paper_set = version.paper_set
    pages = version_sheets(version, rtl=paper_set.rtl, layout_version=paper_set.sheet_layout_version)
    if sheet_no not in pages:
        raise HTTPException(status_code=400, detail="מספר דף לא קיים בגרסה")
    return pages[sheet_no]


async def exam_versions(exam_id: int, db: AsyncSession) -> list[ExamPaperVersion]:
    rows = await db.execute(
        select(ExamPaperVersion)
        .join(ExamPaperSet, ExamPaperSet.id == ExamPaperVersion.set_id)
        .options(selectinload(ExamPaperVersion.paper_set))
        .where(ExamPaperSet.exam_id == exam_id, ExamPaperSet.answer_sheet.is_(True))
        .order_by(ExamPaperSet.id, ExamPaperVersion.label)
    )
    return list(rows.scalars().all())


def scan_layout(versions: list[ExamPaperVersion]) -> dict:
    """Tout ce que le lecteur du navigateur doit savoir, en millimètres sur la page A4."""
    out = []
    for version in versions:
        paper_set = version.paper_set
        pages = version_sheets(version, rtl=paper_set.rtl, layout_version=paper_set.sheet_layout_version)
        out.append(
            {
                "public_code": version.public_code,
                "version_id": version.id,
                "label": version.label,
                "set_id": paper_set.id,
                "rtl": paper_set.rtl,
                "sheets": [
                    {
                        "sheet_no": no,
                        "questions": [
                            {
                                "question_id": q.question_id,
                                "number": q.number,
                                "multiple": q.multiple,
                                "option_ids": q.option_ids,
                                "boxes": [list(b) for b in q.boxes],
                            }
                            for q in questions
                        ],
                    }
                    for no, questions in pages.items()
                ],
            }
        )
    return {
        "page": [sheet.PAGE_W, sheet.PAGE_H],
        "markers": [list(b) for b in sheet.corner_markers()],
        "qr": list(sheet.qr_box()),
        "versions": out,
    }


# --- Enregistrement d'une feuille ---------------------------------------------------------------


def read_sheet(questions: list[SheetQuestion], marks: dict[str, dict]) -> tuple[dict, dict, dict]:
    """(réponses lues, questions à vérifier, taux conservés) pour toutes les questions de la feuille."""
    detected: dict[str, list[int]] = {}
    flags: dict[str, str] = {}
    fill: dict[str, dict] = {}
    for q in questions:
        key = str(q.question_id)
        mark = marks.get(key) or {}
        values = [float(v) for v in mark.get("fill") or []]
        ring = [float(v) for v in mark.get("ring") or []]
        reading = read_row(values, ring, multiple=q.multiple, option_count=len(q.option_ids))
        detected[key] = [q.option_ids[i] for i in reading.positions]
        if reading.flag:
            flags[key] = reading.flag
        fill[key] = {"fill": [round(v, 3) for v in values], "ring": [round(v, 3) for v in ring]}
    return detected, flags, fill


async def version_by_code(public_code: str, db: AsyncSession) -> ExamPaperVersion:
    row = await db.execute(
        select(ExamPaperVersion)
        .options(selectinload(ExamPaperVersion.paper_set))
        .where(ExamPaperVersion.public_code == public_code.strip().upper())
    )
    version = row.scalar_one_or_none()
    if version is None:
        raise HTTPException(status_code=404, detail=_ERR_UNKNOWN_CODE)
    return version


async def create_scan_sheet(
    exam: Exam,
    user: User,
    *,
    public_code: str,
    sheet_no: int,
    marks: dict[str, dict],
    image: bytes,
    content_type: str,
    db: AsyncSession,
) -> ExamScanSheet:
    version = await version_by_code(public_code, db)
    if version.paper_set.exam_id != exam.id:
        raise HTTPException(status_code=400, detail=_ERR_OTHER_EXAM)
    if content_type not in IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="סוג קובץ לא נתמך")
    if not image or len(image) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="התמונה גדולה מדי")
    detected, flags, fill = read_sheet(_sheet_questions(version, sheet_no), marks)
    scan = ExamScanSheet(
        exam_id=exam.id,
        version_id=version.id,
        sheet_no=sheet_no,
        uploaded_by_id=user.id,
        detected=detected,
        answers=dict(detected),
        flags=flags,
        fill=fill,
    )
    db.add(scan)
    await db.flush()
    db.add(ExamScanImage(sheet_id=scan.id, content_type=content_type, content=image))
    await db.commit()
    return await load_scan_sheet(scan.id, db)


async def load_scan_sheet(sheet_id: int, db: AsyncSession) -> ExamScanSheet:
    row = await db.execute(
        select(ExamScanSheet)
        .options(selectinload(ExamScanSheet.version).selectinload(ExamPaperVersion.paper_set))
        .where(ExamScanSheet.id == sheet_id)
        .execution_options(populate_existing=True)
    )
    scan = row.scalar_one_or_none()
    if scan is None:
        raise HTTPException(status_code=404, detail=_ERR_NOT_FOUND)
    return scan


async def list_scan_sheets(exam_id: int, db: AsyncSession) -> list[ExamScanSheet]:
    rows = await db.execute(
        select(ExamScanSheet)
        .options(selectinload(ExamScanSheet.version).selectinload(ExamPaperVersion.paper_set))
        .where(ExamScanSheet.exam_id == exam_id)
        .order_by(ExamScanSheet.id)
    )
    return list(rows.scalars().all())


async def scan_image(sheet_id: int, db: AsyncSession) -> ExamScanImage:
    row = await db.execute(select(ExamScanImage).where(ExamScanImage.sheet_id == sheet_id))
    image = row.scalar_one_or_none()
    if image is None:
        raise HTTPException(status_code=404, detail=_ERR_NOT_FOUND)
    return image


def scan_status(scan: ExamScanSheet) -> str:
    if scan.validated_at is not None:
        return "validated"
    if scan.flags:
        return "review"
    if scan.student_id is None or scan.exam_session_id is None:
        return "student"
    return "ready"


# --- Élèves et groupes ---------------------------------------------------------------------------


def offering_label(offering: CourseOffering) -> str:
    catalog = offering.catalog_course.name if offering.catalog_course else ""
    return f"{catalog} — {offering.group_name} ({offering.academic_year}, סמסטר {offering.semester})"


async def teacher_sessions(exam: Exam, user: User, db: AsyncSession) -> list[ExamSession]:
    """Groupes de l'examen gérés par l'enseignant (tous pour un administrateur)."""
    stmt = (
        select(ExamSession)
        .join(CourseOffering, CourseOffering.id == ExamSession.offering_id)
        .options(selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course))
        .where(ExamSession.exam_id == exam.id)
        .order_by(ExamSession.id)
    )
    if user.role != UserRole.ADMIN:
        stmt = stmt.where(offering_managed_by_clause(user.id))
    return list((await db.execute(stmt)).scalars().all())


async def session_students(session_ids: list[int], db: AsyncSession) -> dict[int, list[User]]:
    if not session_ids:
        return {}
    rows = await db.execute(
        select(ExamSession.id, User)
        .join(CourseEnrollment, CourseEnrollment.offering_id == ExamSession.offering_id)
        .join(User, User.id == CourseEnrollment.student_id)
        .where(ExamSession.id.in_(session_ids), CourseEnrollment.status == EnrollmentStatus.APPROVED)
        .order_by(User.full_name)
    )
    out: dict[int, list[User]] = {sid: [] for sid in session_ids}
    for sid, student in rows.all():
        out[sid].append(student)
    return out


async def _check_student(scan: ExamScanSheet, session_id: int, student_id: int, user: User, db: AsyncSession) -> None:
    exam = await db.get(Exam, scan.exam_id)
    sessions = {s.id for s in await teacher_sessions(exam, user, db)}
    if session_id not in sessions:
        raise HTTPException(status_code=400, detail="הקבוצה לא שייכת למבחן")
    students = await session_students([session_id], db)
    if student_id not in {s.id for s in students[session_id]}:
        raise HTTPException(status_code=400, detail="התלמיד לא רשום בקבוצה")


# --- Corrections de l'enseignant ----------------------------------------------------------------


def _clean_answers(scan: ExamScanSheet, answers: dict[str, list[int]]) -> dict[str, list[int]]:
    """Réponses corrigées : seulement des questions de la feuille et des options de la question."""
    allowed = {
        str(q.question_id): (q.option_ids, q.multiple) for q in _sheet_questions(scan.version, scan.sheet_no)
    }
    cleaned: dict[str, list[int]] = {}
    for key, selected in answers.items():
        if key not in allowed:
            raise HTTPException(status_code=400, detail="שאלה לא קיימת בגיליון")
        option_ids, multiple = allowed[key]
        chosen = [int(o) for o in dict.fromkeys(selected)]
        if any(o not in option_ids for o in chosen):
            raise HTTPException(status_code=400, detail="תשובה לא קיימת בשאלה")
        if not multiple and len(chosen) > 1:
            raise HTTPException(status_code=400, detail="שאלה עם תשובה אחת בלבד")
        cleaned[key] = chosen
    return cleaned


async def update_scan_sheet(
    scan: ExamScanSheet,
    user: User,
    *,
    answers: dict[str, list[int]] | None,
    student_id: int | None,
    session_id: int | None,
    set_student: bool,
    db: AsyncSession,
) -> ExamScanSheet:
    """Corrige des réponses (la question n'est plus à vérifier) et / ou choisit l'élève."""
    if answers:
        cleaned = _clean_answers(scan, answers)
        scan.answers = {**scan.answers, **cleaned}
        scan.flags = {k: v for k, v in scan.flags.items() if k not in cleaned}
    if set_student:
        if scan.validated_at is not None and (student_id, session_id) != (scan.student_id, scan.exam_session_id):
            raise HTTPException(status_code=409, detail="הגיליון כבר אושר לתלמיד אחר — יש למחוק ולסרוק מחדש")
        if (student_id is None) != (session_id is None):
            raise HTTPException(status_code=400, detail="יש לשלוח תלמיד וקבוצה יחד")
        if student_id is not None and session_id is not None:
            await _check_student(scan, session_id, student_id, user, db)
        scan.student_id, scan.exam_session_id = student_id, session_id
    if scan.validated_at is not None and answers:
        await _apply_to_attempt(scan, db)
    await db.commit()
    return await load_scan_sheet(scan.id, db)


# --- Validation : la feuille devient la copie de l'élève ----------------------------------------


async def _paper_attempt_ids(attempt_id: int, db: AsyncSession, *, except_sheet: int) -> list[int]:
    rows = await db.execute(
        select(ExamScanSheet.id).where(
            ExamScanSheet.attempt_id == attempt_id, ExamScanSheet.id != except_sheet
        )
    )
    return list(rows.scalars().all())


async def _attempt_for(scan: ExamScanSheet, db: AsyncSession) -> StudentExamAttempt:
    row = await db.execute(
        select(StudentExamAttempt).where(
            StudentExamAttempt.exam_session_id == scan.exam_session_id,
            StudentExamAttempt.student_id == scan.student_id,
        )
    )
    attempt = row.scalars().first()
    if attempt is None:
        attempt = StudentExamAttempt(exam_session_id=scan.exam_session_id, student_id=scan.student_id)
        db.add(attempt)
        await db.flush()
        return attempt
    if not await _paper_attempt_ids(attempt.id, db, except_sheet=scan.id):
        # Première feuille papier de l'élève : la copie papier remplace la copie en ligne.
        await db.execute(delete(Answer).where(Answer.attempt_id == attempt.id))
        await db.execute(
            delete(OpenAnswerEvaluation).where(
                OpenAnswerEvaluation.attempt_id == attempt.id, OpenAnswerEvaluation.for_practice.is_(False)
            )
        )
    return attempt


async def _apply_to_attempt(scan: ExamScanSheet, db: AsyncSession) -> None:
    attempt = await db.get(StudentExamAttempt, scan.attempt_id)
    existing = {
        a.question_id: a
        for a in (await db.execute(select(Answer).where(Answer.attempt_id == attempt.id))).scalars()
    }
    for key, selected in scan.answers.items():
        qid = int(key)
        if qid in existing:
            existing[qid].selected_option_ids = list(selected)
        else:
            db.add(Answer(attempt_id=attempt.id, question_id=qid, selected_option_ids=list(selected)))
    await db.flush()
    await recalculate_attempt_score(attempt, scan.exam_id, db, for_practice=False)


async def _drop_replaced_sheets(scan: ExamScanSheet, db: AsyncSession) -> None:
    """Feuilles validées plus tôt pour cet élève que la nouvelle remplace.

    Même version et même numéro : remplacée. Autre version (erreur d'attribution, copie refaite) :
    toutes les feuilles de l'ancienne version partent, et les réponses aux QCM repartent de zéro,
    pour que la copie ne garde pas des réponses venant de deux versions.
    """
    rows = (
        await db.execute(
            select(ExamScanSheet.id, ExamScanSheet.version_id, ExamScanSheet.sheet_no).where(
                ExamScanSheet.attempt_id == scan.attempt_id, ExamScanSheet.id != scan.id
            )
        )
    ).all()
    other_version = [sid for sid, version_id, _ in rows if version_id != scan.version_id]
    same_sheet = [sid for sid, version_id, no in rows if version_id == scan.version_id and no == scan.sheet_no]
    if other_version:
        await db.execute(delete(Answer).where(Answer.attempt_id == scan.attempt_id))
    await delete_scan_rows(other_version + same_sheet, db)


async def validate_scan_sheet(scan: ExamScanSheet, db: AsyncSession) -> ExamScanSheet:
    if scan.flags:
        raise HTTPException(status_code=409, detail="יש שאלות שעדיין צריך לבדוק")
    if scan.student_id is None or scan.exam_session_id is None:
        raise HTTPException(status_code=409, detail="יש לבחור תלמיד")
    session = await db.get(ExamSession, scan.exam_session_id)
    if session is None or session.exam_id != scan.exam_id:
        raise HTTPException(status_code=400, detail="הקבוצה לא שייכת למבחן")
    if session.grading_locked:
        raise HTTPException(status_code=409, detail="הציונים של הקבוצה נעולים")
    attempt = await _attempt_for(scan, db)
    now = datetime.now(timezone.utc)
    attempt.started_at = attempt.started_at or now
    attempt.submitted_at = now
    attempt.expires_at = None
    attempt.can_resubmit = False
    scan.attempt_id = attempt.id
    scan.validated_at = now
    await db.flush()
    await _drop_replaced_sheets(scan, db)
    await _apply_to_attempt(scan, db)
    await db.commit()
    return await load_scan_sheet(scan.id, db)


# --- Points des questions ouvertes (copies papier) ----------------------------------------------


async def open_questions(exam_id: int, db: AsyncSession) -> list[Question]:
    rows = await db.execute(
        select(Question)
        .where(Question.exam_id == exam_id, Question.question_type.in_(list(OPEN_TYPES)))
        .order_by(Question.order_index, Question.id)
    )
    return list(rows.scalars().all())


async def paper_attempts(exam_id: int, db: AsyncSession) -> list[StudentExamAttempt]:
    """Copies venant d'au moins une feuille validée."""
    ids = select(ExamScanSheet.attempt_id).where(
        ExamScanSheet.exam_id == exam_id, ExamScanSheet.attempt_id.is_not(None)
    )
    rows = await db.execute(
        select(StudentExamAttempt)
        .options(selectinload(StudentExamAttempt.open_evaluations))
        .where(StudentExamAttempt.id.in_(ids))
        .order_by(StudentExamAttempt.id)
        .execution_options(populate_existing=True)
    )
    return list(rows.scalars().all())


async def set_open_scores(
    attempt: StudentExamAttempt, exam_id: int, scores: dict[int, float | None], db: AsyncSession
) -> StudentExamAttempt:
    """Points saisis par l'enseignant ; None efface la note de la question."""
    questions = {q.id: q for q in await open_questions(exam_id, db)}
    existing = {
        e.question_id: e
        for e in (
            await db.execute(
                select(OpenAnswerEvaluation).where(
                    OpenAnswerEvaluation.attempt_id == attempt.id, OpenAnswerEvaluation.for_practice.is_(False)
                )
            )
        ).scalars()
    }
    for qid, points in scores.items():
        question = questions.get(qid)
        if question is None:
            raise HTTPException(status_code=400, detail="שאלה פתוחה לא קיימת במבחן")
        row = existing.get(qid)
        if points is None:
            if row is not None:
                await db.delete(row)
            continue
        value = clamp_open_score(points, question.points or 0)
        if row is None:
            db.add(
                OpenAnswerEvaluation(
                    attempt_id=attempt.id, question_id=qid, for_practice=False,
                    language="he", appreciation="", suggested_score=value,
                )
            )
        else:
            row.suggested_score = value
    await db.flush()
    await recalculate_attempt_score(attempt, exam_id, db, for_practice=False)
    await db.commit()
    return attempt


# --- Suppression --------------------------------------------------------------------------------


async def delete_scan_rows(sheet_ids: list[int], db: AsyncSession) -> None:
    if not sheet_ids:
        return
    await db.execute(delete(ExamScanImage).where(ExamScanImage.sheet_id.in_(sheet_ids)))
    await db.execute(delete(ExamScanSheet).where(ExamScanSheet.id.in_(sheet_ids)))


async def delete_scans_for_exam(exam_id: int, db: AsyncSession) -> None:
    ids = (await db.execute(select(ExamScanSheet.id).where(ExamScanSheet.exam_id == exam_id))).scalars().all()
    await delete_scan_rows(list(ids), db)


async def delete_scans_for_attempt(attempt_id: int, db: AsyncSession) -> None:
    ids = (
        await db.execute(select(ExamScanSheet.id).where(ExamScanSheet.attempt_id == attempt_id))
    ).scalars().all()
    await delete_scan_rows(list(ids), db)


async def forget_scan_student(student_id: int, db: AsyncSession) -> None:
    """Feuilles non validées attribuées à un élève supprimé : elles redeviennent sans élève."""
    await db.execute(
        update(ExamScanSheet)
        .where(ExamScanSheet.student_id == student_id)
        .values(student_id=None, exam_session_id=None)
    )


async def forget_scan_session(session_id: int, db: AsyncSession) -> None:
    await db.execute(
        update(ExamScanSheet)
        .where(ExamScanSheet.exam_session_id == session_id)
        .values(student_id=None, exam_session_id=None)
    )
