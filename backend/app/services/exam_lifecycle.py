from datetime import datetime, timezone

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.course import CourseCatalog, CourseEnrollment, CourseOffering
from app.models.enums import EnrollmentStatus, ExamStatus, NotificationType
from app.models.exam import (
    Answer,
    AttemptIntegrityEvent,
    Exam,
    ExamOfferingExclusion,
    ExamPracticeResult,
    ExamSession,
    PracticeAnswer,
    Question,
    QuestionAiExplanation,
    QuestionOption,
    StudentExamAttempt,
)
from app.models.exam_gemini_generation import (
    ExamGeminiGenerationMessage,
    ExamGeminiGenerationSession,
)
from app.models.exam_gemini_source import ExamGeminiSource
from app.models.notification import Notification
from app.models.paper_set import ExamPaperSet, ExamPaperVersion
from app.models.task import TaskProof, TaskReview, TaskStep
from app.services.catalog_scope import catalog_item_matches_offering
from app.services.exam_kind import apply_exam_kind, exam_kind_value, is_task, is_tirgoul
from app.models.enums import ExamKind
from app.services.exam_sections import copy_sections, delete_exam_sections
from app.services.question_media import copy_image_url_for_duplicate


async def delete_attempt_records(attempt: StudentExamAttempt, db: AsyncSession) -> None:
    from app.services.ai_tutor_store import delete_tutor_rows
    from app.services.scan_sheets import delete_scans_for_attempt

    await delete_scans_for_attempt(attempt.id, db)
    await _delete_attempt_task_rows(attempt.id, db)
    await delete_tutor_rows(db, attempt_id=attempt.id)
    for answer in (
        await db.execute(select(Answer).where(Answer.attempt_id == attempt.id))
    ).scalars():
        await db.delete(answer)
    for answer in (
        await db.execute(select(PracticeAnswer).where(PracticeAnswer.attempt_id == attempt.id))
    ).scalars():
        await db.delete(answer)
    for result in (
        await db.execute(
            select(ExamPracticeResult).where(ExamPracticeResult.attempt_id == attempt.id)
        )
    ).scalars():
        await db.delete(result)
    for expl in (
        await db.execute(
            select(QuestionAiExplanation).where(QuestionAiExplanation.attempt_id == attempt.id)
        )
    ).scalars():
        await db.delete(expl)
    for event in (
        await db.execute(
            select(AttemptIntegrityEvent).where(AttemptIntegrityEvent.attempt_id == attempt.id)
        )
    ).scalars():
        await db.delete(event)
    await db.delete(attempt)


async def ensure_draft_session(
    exam_id: int, offering_id: int, db: AsyncSession
) -> ExamSession:
    """Session brouillon pour un groupe — affichage « טיוטה » et édition avant activation."""
    result = await db.execute(
        select(ExamSession).where(
            ExamSession.exam_id == exam_id,
            ExamSession.offering_id == offering_id,
        )
    )
    session = result.scalar_one_or_none()
    if session:
        return session
    session = ExamSession(
        exam_id=exam_id,
        offering_id=offering_id,
        status=ExamStatus.DRAFT,
    )
    db.add(session)
    await db.flush()
    return session


async def _matching_tirgoul_offerings(exam: Exam, db: AsyncSession) -> list[CourseOffering]:
    from app.services.exam_group_removal import offering_ids_excluding_exam

    rows = await db.execute(
        select(CourseOffering).where(CourseOffering.catalog_course_id == exam.catalog_course_id)
    )
    hidden = await offering_ids_excluding_exam(db, exam.id)
    matched = [o for o in rows.scalars().all() if o.id not in hidden and catalog_item_matches_offering(exam, o)]
    return await _only_private_owner_groups(exam, matched, db)


async def _only_private_owner_groups(exam: Exam, offerings: list[CourseOffering], db: AsyncSession) -> list[CourseOffering]:
    if not exam.private_student_id or not offerings:
        return offerings
    rows = await db.execute(
        select(CourseEnrollment.offering_id).where(
            CourseEnrollment.student_id == exam.private_student_id,
            CourseEnrollment.status == EnrollmentStatus.APPROVED,
            CourseEnrollment.offering_id.in_([item.id for item in offerings]),
        )
    )
    allowed = set(rows.scalars().all())
    return [item for item in offerings if item.id in allowed]


async def _ensure_tirgoul_offering_sessions(exam: Exam, db: AsyncSession) -> None:
    for offering in await _matching_tirgoul_offerings(exam, db):
        await ensure_draft_session(exam.id, offering.id, db)


async def _activate_draft_tirgoul_sessions(exam: Exam, db: AsyncSession) -> None:
    result = await db.execute(select(ExamSession).where(ExamSession.exam_id == exam.id))
    now = datetime.now(timezone.utc)
    for session in result.scalars().all():
        if session.status != ExamStatus.DRAFT:
            continue
        session.status = ExamStatus.ACTIVE
        session.activated_at = now
        session.integrity_mode_enabled = False
        await notify_exam_available_to_pending_students(session, exam, db)


async def _delete_attempt_task_rows(attempt_id: int, db: AsyncSession) -> None:
    for model in (TaskProof, TaskReview):
        rows = await db.execute(select(model).where(model.attempt_id == attempt_id))
        for row in rows.scalars():
            await db.delete(row)


async def _auto_open_practice(exam: Exam, db: AsyncSession) -> bool:
    """Un תרגול personnel s'ouvre seul. Celui d'une classe attend le bouton du prof."""
    if exam.private_student_id:
        return True
    catalog = await db.get(CourseCatalog, exam.catalog_course_id)
    return bool(catalog and catalog.owner_student_id)


async def _prepare_practice_sessions(exam: Exam, db: AsyncSession) -> None:
    await _ensure_tirgoul_offering_sessions(exam, db)
    if await _auto_open_practice(exam, db):
        await _activate_draft_tirgoul_sessions(exam, db)


async def open_task_sessions_if_ready(exam: Exam | None, db: AsyncSession) -> None:
    if not is_task(exam):
        return
    assert exam is not None
    count = await db.scalar(select(func.count()).select_from(TaskStep).where(TaskStep.exam_id == exam.id))
    if not count:
        return
    await _prepare_practice_sessions(exam, db)


async def open_tirgoul_sessions_if_ready(exam: Exam | None, db: AsyncSession) -> None:
    if not is_tirgoul(exam):
        return
    assert exam is not None
    qcount = await db.scalar(select(func.count()).select_from(Question).where(Question.exam_id == exam.id))
    if not qcount:
        return
    await _prepare_practice_sessions(exam, db)


def can_delete_exam(is_tirgoul_exam: bool, activated: bool) -> bool:
    """Un תרגול s'ouvre seul : l'activation ne bloque pas sa suppression."""
    return is_tirgoul_exam or not activated


async def _activated_exam_ids(exam_ids: list[int], db: AsyncSession) -> set[int]:
    rows = await db.execute(
        select(ExamSession.exam_id)
        .where(ExamSession.exam_id.in_(exam_ids), ExamSession.status != ExamStatus.DRAFT)
        .distinct()
    )
    return set(rows.scalars().all())


async def _tirgoul_exam_ids(exam_ids: list[int], db: AsyncSession) -> set[int]:
    rows = await db.execute(
        select(Exam.id).where(
            Exam.id.in_(exam_ids),
            or_(Exam.is_tirgoul.is_(True), Exam.kind == ExamKind.TASK.value),
        )
    )
    return set(rows.scalars().all())


async def exams_can_delete_map(exam_ids: list[int], db: AsyncSession) -> dict[int, bool]:
    if not exam_ids:
        return {}
    activated = await _activated_exam_ids(exam_ids, db)
    tirgoul = await _tirgoul_exam_ids(exam_ids, db)
    return {
        exam_id: can_delete_exam(exam_id in tirgoul, exam_id in activated)
        for exam_id in exam_ids
    }


async def exam_delete_allowed(exam: Exam, db: AsyncSession) -> bool:
    activated = await exam_has_non_draft_sessions(exam.id, db)
    return can_delete_exam(is_tirgoul(exam) or is_task(exam), activated)


async def exam_has_non_draft_sessions(exam_id: int, db: AsyncSession) -> bool:
    count = await db.scalar(
        select(func.count())
        .select_from(ExamSession)
        .where(ExamSession.exam_id == exam_id, ExamSession.status != ExamStatus.DRAFT)
    )
    return (count or 0) > 0


async def duplicate_exam_to_catalog(
    source: Exam,
    *,
    target_catalog_course_id: int,
    owner_teacher_id: int,
    title: str,
    db: AsyncSession,
    bind_teacher_scope: bool = True,
) -> Exam:
    result = await db.execute(
        select(Question)
        .options(selectinload(Question.options))
        .where(Question.exam_id == source.id)
        .order_by(Question.order_index, Question.id)
    )
    questions = result.scalars().all()

    copy = Exam(
        catalog_course_id=target_catalog_course_id,
        created_by_id=owner_teacher_id,
        scope_teacher_id=owner_teacher_id if bind_teacher_scope else None,
        scope_academic_year=None,
        scope_semester=None,
        scope_group_name=None,
        title=title,
        description=source.description,
        duration_minutes=source.duration_minutes,
        shuffle_questions=source.shuffle_questions,
        shuffle_options=source.shuffle_options,
        show_detailed_correction=source.show_detailed_correction,
        ai_tutor_enabled=source.ai_tutor_enabled,
        warning_minutes=source.warning_minutes,
        auto_submit_on_timeout=source.auto_submit_on_timeout,
        default_multiple_scoring=source.default_multiple_scoring,
        questions_language=source.questions_language,
        is_tirgoul=source.is_tirgoul,
        kind=exam_kind_value(source),
        score_cap=source.score_cap,
    )
    apply_exam_kind(copy, bool(source.is_tirgoul))
    _keep_private_scope(copy, source)
    db.add(copy)
    await db.flush()
    section_ids = await copy_sections(source.id, copy.id, db)

    for q in questions:
        new_q = Question(
            exam_id=copy.id,
            section_id=section_ids.get(q.section_id),
            text=q.text,
            image_url=copy_image_url_for_duplicate(q.image_url, source.id, copy.id),
            question_type=q.question_type,
            order_index=q.order_index,
            points=q.points,
            multiple_scoring_mode=q.multiple_scoring_mode,
            model_answer=q.model_answer,
            model_answer_source=q.model_answer_source,
            ai_notes=q.ai_notes,
        )
        db.add(new_q)
        await db.flush()
        for opt in q.options:
            db.add(
                QuestionOption(
                    question_id=new_q.id,
                    text=opt.text,
                    image_url=copy_image_url_for_duplicate(opt.image_url, source.id, copy.id),
                    is_correct=opt.is_correct,
                    order_index=opt.order_index,
                )
            )

    if is_task(copy):
        from app.services.task_service import copy_task_steps

        await copy_task_steps(source.id, copy.id, db)
    await open_tirgoul_sessions_if_ready(copy, db)
    await open_task_sessions_if_ready(copy, db)
    return copy


def _keep_private_scope(copy: Exam, source: Exam) -> None:
    if not source.private_student_id:
        return
    copy.private_student_id = source.private_student_id
    copy.scope_teacher_id = None
    copy.scope_academic_year = source.scope_academic_year
    copy.scope_semester = source.scope_semester
    copy.scope_group_name = source.scope_group_name


async def duplicate_exam(
    source: Exam,
    title: str,
    created_by_id: int,
    db: AsyncSession,
    *,
    bind_teacher_scope: bool = True,
) -> Exam:
    return await duplicate_exam_to_catalog(
        source,
        target_catalog_course_id=source.catalog_course_id,
        owner_teacher_id=created_by_id,
        title=title,
        db=db,
        bind_teacher_scope=bind_teacher_scope,
    )


async def _delete_gemini_generation_for_exam(exam_id: int, db: AsyncSession) -> None:
    sessions = (
        await db.execute(
            select(ExamGeminiGenerationSession).where(ExamGeminiGenerationSession.exam_id == exam_id)
        )
    ).scalars().all()
    for session in sessions:
        for msg in (
            await db.execute(
                select(ExamGeminiGenerationMessage).where(
                    ExamGeminiGenerationMessage.session_id == session.id
                )
            )
        ).scalars():
            await db.delete(msg)
        await db.delete(session)


async def _delete_gemini_sources_for_exam(exam_id: int, db: AsyncSession) -> None:
    for src in (
        await db.execute(select(ExamGeminiSource).where(ExamGeminiSource.exam_id == exam_id))
    ).scalars():
        await db.delete(src)


async def _clear_exam_notifications(exam_id: int, db: AsyncSession) -> None:
    result = await db.execute(select(Notification).where(Notification.related_exam_id == exam_id))
    for notif in result.scalars():
        notif.related_exam_id = None


async def _delete_exam_side_rows(exam_id: int, db: AsyncSession) -> None:
    await _delete_gemini_generation_for_exam(exam_id, db)
    await _delete_gemini_sources_for_exam(exam_id, db)
    await _clear_exam_notifications(exam_id, db)
    await db.execute(delete(ExamOfferingExclusion).where(ExamOfferingExclusion.exam_id == exam_id))
    await _delete_paper_sets(exam_id, db)


async def _delete_paper_sets(exam_id: int, db: AsyncSession) -> None:
    """Tirages papier de l'examen et leurs versions (sinon la clé étrangère bloque la suppression)."""
    from app.services.scan_sheets import delete_scans_for_exam

    await delete_scans_for_exam(exam_id, db)
    set_ids = select(ExamPaperSet.id).where(ExamPaperSet.exam_id == exam_id)
    await db.execute(delete(ExamPaperVersion).where(ExamPaperVersion.set_id.in_(set_ids)))
    await db.execute(delete(ExamPaperSet).where(ExamPaperSet.exam_id == exam_id))


async def delete_private_exams_on_offering(db: AsyncSession, offering_id: int) -> None:
    ids = (
        await db.execute(
            select(Exam.id)
            .join(ExamSession, ExamSession.exam_id == Exam.id)
            .where(ExamSession.offering_id == offering_id, Exam.private_student_id.is_not(None))
        )
    ).scalars().all()
    for exam_id in ids:
        await delete_exam_cascade(exam_id, db)


async def delete_exam_cascade(exam_id: int, db: AsyncSession) -> None:
    await _delete_exam_side_rows(exam_id, db)
    sessions = (
        await db.execute(select(ExamSession).where(ExamSession.exam_id == exam_id))
    ).scalars().all()
    for session in sessions:
        attempts = (
            await db.execute(
                select(StudentExamAttempt).where(StudentExamAttempt.exam_session_id == session.id)
            )
        ).scalars().all()
        for attempt in attempts:
            await delete_attempt_records(attempt, db)
        await db.delete(session)

    steps = (await db.execute(select(TaskStep).where(TaskStep.exam_id == exam_id))).scalars().all()
    for step in steps:
        await db.delete(step)

    questions = (
        await db.execute(select(Question).where(Question.exam_id == exam_id))
    ).scalars().all()
    for question in questions:
        for opt in (
            await db.execute(select(QuestionOption).where(QuestionOption.question_id == question.id))
        ).scalars():
            await db.delete(opt)
        await db.delete(question)
    await db.flush()
    await delete_exam_sections(exam_id, db)

    exam = await db.get(Exam, exam_id)
    if exam:
        await db.delete(exam)


def attempt_in_progress(attempt: StudentExamAttempt | None) -> bool:
    return bool(attempt and attempt.started_at and not attempt.submitted_at)


def attempt_submitted(attempt: StudentExamAttempt | None) -> bool:
    return bool(attempt and attempt.submitted_at and not attempt.can_resubmit)


def session_allows_student_work(
    session: ExamSession, attempt: StudentExamAttempt | None
) -> bool:
    """Accès passation / brouillon : actif (sans copie déjà rendue), ou fermé si en cours."""
    if attempt_submitted(attempt):
        return False
    if session.status == ExamStatus.ACTIVE:
        return True
    if session.status == ExamStatus.CLOSED and not session.results_published:
        return attempt_in_progress(attempt)
    return False


async def notify_exam_available_to_pending_students(
    session: ExamSession, exam: Exam, db: AsyncSession
) -> None:
    """Notifie les inscrits qui n'ont pas encore rendu. Une matala privée ne part vers personne."""
    if exam.private_student_id is not None:
        return
    attempts = (
        await db.execute(
            select(StudentExamAttempt).where(StudentExamAttempt.exam_session_id == session.id)
        )
    ).scalars().all()
    submitted_ids = {
        a.student_id for a in attempts if a.submitted_at and not a.can_resubmit
    }
    enrollments = (
        await db.execute(
            select(CourseEnrollment).where(
                CourseEnrollment.offering_id == session.offering_id,
                CourseEnrollment.status == EnrollmentStatus.APPROVED,
            )
        )
    ).scalars().all()
    for enr in enrollments:
        if enr.student_id in submitted_ids:
            continue
        db.add(
            Notification(
                user_id=enr.student_id,
                type=NotificationType.EXAM_AVAILABLE,
                title="מבחן זמין שוב",
                body=exam.title,
                related_exam_id=exam.id,
                related_offering_id=session.offering_id,
            )
        )


def student_visible_session_statuses() -> tuple[ExamStatus, ...]:
    """Statuts listés côté élève — les brouillons restent cachés."""
    return (ExamStatus.ACTIVE, ExamStatus.CLOSED)


def class_sessions_clause():
    """Sessions d'une matala de classe : les matalot privées d'un élève en sont absentes."""
    return ExamSession.exam_id.in_(select(Exam.id).where(Exam.private_student_id.is_(None)))


def student_visible_sessions_clause(student_id: int):
    """Sessions de classe, plus les matalot privées de cet élève. Les מטלות masquées en sont absentes."""
    from app.services.exam_visibility import visible_exam_ids_for_student

    return and_(
        ExamSession.status.in_(student_visible_session_statuses()),
        ExamSession.exam_id.in_(visible_exam_ids_for_student(student_id)),
    )
