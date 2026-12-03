import random
from pathlib import Path
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from starlette.responses import Response

from app.database import get_db
from app.dependencies import get_current_user, require_roles
from app.models.course import CourseCatalog, CourseEnrollment, CourseOffering
from app.models.enums import EnrollmentStatus, ExamKind, ExamStatus, UserRole
from app.models.exam import Answer, Exam, ExamSection, ExamSession, Question, QuestionOption, StudentExamAttempt
from app.models.notification import Notification
from app.models.enums import NotificationType
from app.models.user import User
from app.services.utc_time import as_utc
from app.schemas.gemini_questions import (
    GeminiGenerateQuestionsRequest,
    GeminiGenerateQuestionsResponse,
)
from app.schemas.exam import (
    AnswerKeyUpdateRequest,
    AnswerKeyUpdateResponse,
    AttemptResponse,
    ExamCreate,
    ExamDetailResponse,
    ExamDuplicateRequest,
    ExamSectionResponse,
    ExamStudentVisibilityUpdate,
    ExamReviewQuestion,
    ExamReviewResponse,
    ExamResponse,
    ExamTakeResponse,
    ExamUpdate,
    PracticeResultResponse,
    ExamSessionActivate,
    ExamSessionResponse,
    ExamSessionResultsResponse,
    IntegrityEventsRequest,
    QuestionCreate,
    QuestionResponse,
    QuestionUpdate,
    QuestionsImportRequest,
    QuestionsImportResponse,
    QuestionsReorderRequest,
    StudentExamResultRow,
    StudentExamSessionRow,
    StudentOfferingExamsBoard,
    TeacherOfferingExamsBoard,
    SavedAnswerDraft,
    SubmitExamRequest,
    StudentQuestionOptionResponse,
    StudentQuestionResponse,
)
from app.services.exam_group_removal import (
    assert_not_excluded,
    excluded_exam_ids,
    remove_exam_from_group,
    without_excluded,
)
from app.services.exam_visibility import ensure_student_can_see_exam
from app.services.exam_lifecycle import (
    class_sessions_clause,
    delete_exam_cascade,
    student_visible_sessions_clause,
    duplicate_exam,
    ensure_draft_session,
    exam_delete_allowed,
    exams_can_delete_map,
    notify_exam_available_to_pending_students,
    open_task_sessions_if_ready,
    open_tirgoul_sessions_if_ready,
    session_allows_student_work,
)
from app.services.practice_release import block_session, deploy_exam_on_offering, deploy_session, should_record_score
from app.services.option_shuffle import shuffled_options
from app.services.personal_subject import prepare_student_create, student_may_edit_exam
from app.services.ai_tutor_access import tutor_enabled_for
from app.services.exam_kind import (
    apply_exam_kind,
    apply_task_kind,
    exam_kind_value,
    integrity_on_activate,
    is_task,
    is_tirgoul,
    should_shuffle_options,
    should_shuffle_questions,
    student_sees_official_results,
)
from app.services.exam_questions import (
    delete_question,
    exam_has_active_sessions,
    load_question_with_options,
    next_question_order_index,
    persist_question,
    reorder_questions,
    update_question,
    validate_question_body,
)
from app.services.exam_answer_key_apply import apply_answer_key_and_regrade
from app.services.catalog_item_response import scope_to_response
from app.services.course_helpers import offering_eager_options, offering_to_response
from app.services.offering_access import is_offering_member, offering_managed_by_clause
from app.services.catalog_teacher import enforce_teacher_scope_id, teacher_owns_catalog
from app.services.catalog_scope import (
    apply_scope_fields,
    catalog_item_matches_offering,
    catalog_item_visible_to_teacher,
    load_scope_teacher_names,
    scope_teacher_filter,
    teacher_can_edit_catalog_item,
    widen_scope_for_offering,
)

from app.services.gemini_question_generation import generate_exam_questions_text
from app.services.exam_pdf import build_exam_pdf_bytes, pdf_content_disposition
from app.services.pdf_header import resolve_exam_header, template_logo
from app.schemas.pdf_header import ExamPdfExportBody, PdfHeaderFields
from app.services.task_pdf import build_task_pdf_bytes
from app.services.task_service import list_steps
from app.services.exam_board_service import (
    build_student_session_rows,
    load_student_exam_sessions,
    display_counts_by_exam,
    question_counts_by_exam_id,
    sessions_to_responses,
)
from app.services.exam_practice_service import (
    finalize_practice_submission,
    get_submitted_attempt,
    list_practice_results,
    practice_answer_maps,
    save_practice_answers,
    start_practice,
)
from app.services.exam_submit_service import (
    auto_submit_if_expired,
    finalize_exam_submission,
    restart_resubmit_attempt,
    save_draft_answers,
)
from app.services.exam_review import review_question_row
from app.services.exam_sections import list_sections, paper_order, scoring_rules
from app.services.scoring import answered_question_ids, uncounted_question_ids
from app.services.open_answer_evaluation import load_evaluations_map, maps_from_answer_rows
from app.services.integrity_service import (
    EXAM_SESSION_TOKEN_HEADER,
    accept_rules,
    assert_exam_session_token,
    bind_exam_session_token,
    ensure_attempt_record,
    get_owned_attempt,
    new_exam_session_token,
    record_events,
    rules_blocking,
)

router = APIRouter(prefix="/exams", tags=["exams"])


def _exam_response(
    exam: Exam,
    question_count: int = 0,
    names: dict[int, str] | None = None,
    *,
    can_delete: bool = True,
) -> ExamResponse:
    names = names or {}
    return ExamResponse(
        id=exam.id,
        catalog_course_id=exam.catalog_course_id,
        title=exam.title,
        description=exam.description,
        duration_minutes=exam.duration_minutes,
        shuffle_questions=exam.shuffle_questions,
        shuffle_options=exam.shuffle_options,
        show_detailed_correction=exam.show_detailed_correction,
        ai_tutor_enabled=bool(exam.ai_tutor_enabled),
        warning_minutes=exam.warning_minutes,
        auto_submit_on_timeout=exam.auto_submit_on_timeout,
        default_multiple_scoring=exam.default_multiple_scoring,
        questions_language=exam.questions_language,
        is_tirgoul=is_tirgoul(exam),
        kind=exam_kind_value(exam),
        question_count=question_count,
        can_delete=can_delete,
        hidden_from_students=bool(exam.hidden_from_students),
        score_cap=exam.score_cap,
        **scope_to_response(exam, names),
    )


def _session_response(session: ExamSession, question_count: int = 0) -> ExamSessionResponse:
    offering = session.offering
    return ExamSessionResponse(
        id=session.id,
        exam_id=session.exam_id,
        offering_id=session.offering_id,
        exam_title=session.exam.title,
        catalog_name=offering.catalog_course.name,
        group_name=offering.group_name,
        academic_year=offering.academic_year,
        semester=offering.semester,
        status=session.status,
        activated_at=session.activated_at,
        closed_at=session.closed_at,
        results_published=session.results_published,
        grading_locked=bool(session.grading_locked),
        integrity_mode_enabled=session.integrity_mode_enabled,
        is_tirgoul=is_tirgoul(session.exam),
        kind=exam_kind_value(session.exam),
        question_count=question_count,
    )


def _refuse_student_class_action(user: User) -> None:
    if user.role == UserRole.STUDENT:
        raise HTTPException(status_code=403, detail="אין הרשאה")


async def _get_teacher_exam(exam_id: int, user: User, db: AsyncSession) -> Exam:
    exam = await db.get(Exam, exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="מטלה לא נמצאה")
    catalog = await db.get(CourseCatalog, exam.catalog_course_id)
    if not catalog:
        raise HTTPException(status_code=404, detail="קורס קטלוג לא נמצא")
    if user.role == UserRole.ADMIN:
        return exam
    if user.role == UserRole.STUDENT:
        if not student_may_edit_exam(exam, catalog, user):
            raise HTTPException(status_code=403, detail="אין הרשאה")
        return exam
    if not teacher_can_edit_catalog_item(exam, user, catalog.teacher_id):
        raise HTTPException(status_code=403, detail="אין הרשאה")
    return exam


async def _managed_offering(offering_id: int, exam: Exam, user: User, db: AsyncSession) -> CourseOffering:
    row = await db.execute(
        select(CourseOffering)
        .options(selectinload(CourseOffering.catalog_course))
        .where(
            CourseOffering.id == offering_id,
            offering_managed_by_clause(user.id),
            CourseOffering.catalog_course_id == exam.catalog_course_id,
        )
    )
    offering = row.scalar_one_or_none()
    if not offering:
        raise HTTPException(status_code=400, detail="הרצת קורס לא תואמת למטלה")
    if not catalog_item_visible_to_teacher(exam, offering.teacher_id):
        raise HTTPException(status_code=403, detail="אין הרשאה להפעיל מבחן זה")
    return offering


async def _get_teacher_session(session_id: int, user: User, db: AsyncSession) -> ExamSession:
    result = await db.execute(
        select(ExamSession)
        .join(CourseOffering)
        .options(
            selectinload(ExamSession.exam),
            selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course),
        )
        .where(ExamSession.id == session_id, offering_managed_by_clause(user.id))
    )
    session = result.scalar_one_or_none()
    if not session or session.exam.private_student_id is not None:
        raise HTTPException(status_code=404, detail="מפגש מטלה לא נמצא")
    return session


async def _student_approved_for_offering(offering_id: int, user: User, db: AsyncSession) -> bool:
    approved = await db.execute(
        select(CourseEnrollment).where(
            CourseEnrollment.offering_id == offering_id,
            CourseEnrollment.student_id == user.id,
            CourseEnrollment.status == EnrollmentStatus.APPROVED,
        )
    )
    return approved.scalar_one_or_none() is not None


async def _question_counts_by_exam_id(
    exam_ids: list[int], db: AsyncSession
) -> dict[int, int]:
    return await question_counts_by_exam_id(exam_ids, db)


async def _load_student_offering_enrollment(
    offering_id: int, user: User, db: AsyncSession
) -> tuple[CourseOffering, CourseEnrollment] | None:
    offering_row = await db.execute(
        select(CourseOffering)
        .options(*offering_eager_options())
        .where(CourseOffering.id == offering_id)
    )
    offering = offering_row.scalar_one_or_none()
    if not offering:
        return None
    enr_row = await db.execute(
        select(CourseEnrollment).where(
            CourseEnrollment.offering_id == offering_id,
            CourseEnrollment.student_id == user.id,
            CourseEnrollment.status.in_(
                [EnrollmentStatus.APPROVED, EnrollmentStatus.PENDING]
            ),
        )
    )
    enrollment = enr_row.scalar_one_or_none()
    if not enrollment:
        return None
    return offering, enrollment


async def _get_student_active_session(session_id: int, user: User, db: AsyncSession) -> ExamSession:
    result = await db.execute(
        select(ExamSession)
        .options(selectinload(ExamSession.exam))
        .where(ExamSession.id == session_id)
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="מטלה לא נמצאה")
    if session.status != ExamStatus.ACTIVE:
        raise HTTPException(status_code=400, detail="המבחן לא פעיל")
    if not await _student_approved_for_offering(session.offering_id, user, db):
        raise HTTPException(status_code=403, detail="אין גישה")
    ensure_student_can_see_exam(session.exam, user.id)
    return session


async def _get_student_session(session_id: int, user: User, db: AsyncSession) -> ExamSession:
    """Session accessible à l'élève inscrit (active ou fermée)."""
    result = await db.execute(
        select(ExamSession)
        .options(selectinload(ExamSession.exam))
        .where(ExamSession.id == session_id)
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="מטלה לא נמצאה")
    if not await _student_approved_for_offering(session.offering_id, user, db):
        raise HTTPException(status_code=403, detail="אין גישה")
    ensure_student_can_see_exam(session.exam, user.id)
    return session


async def _saved_answers_for_attempt(attempt_id: int, db: AsyncSession) -> list[SavedAnswerDraft]:
    result = await db.execute(select(Answer).where(Answer.attempt_id == attempt_id))
    return [
        SavedAnswerDraft(
            question_id=a.question_id,
            selected_option_ids=list(a.selected_option_ids or []),
            text_answer=a.text_answer,
        )
        for a in result.scalars()
    ]


def _take_meta(session: ExamSession, exam: Exam) -> dict:
    return {
        "session_id": session.id,
        "offering_id": session.offering_id,
        "exam_title": exam.title,
        "description": exam.description,
        "duration_minutes": exam.duration_minutes,
        "warning_minutes": exam.warning_minutes,
        "auto_submit_on_timeout": exam.auto_submit_on_timeout,
        "integrity_mode_enabled": session.integrity_mode_enabled,
        "results_published": session.results_published,
        "grading_locked": bool(session.grading_locked),
        "questions_language": exam.questions_language,
        "is_tirgoul": is_tirgoul(exam),
        "kind": exam_kind_value(exam),
        "score_cap": exam.score_cap,
    }


def _attempt_response(
    attempt: StudentExamAttempt,
    exam_id: int,
    *,
    results_published: bool = False,
    include_session_token: bool = False,
    exam: Exam | None = None,
) -> AttemptResponse:
    from app.services.exam_board_service import attempt_response

    hide = bool(attempt.submitted_at and not results_published)
    if is_tirgoul(exam):
        hide = False
    return attempt_response(
        attempt,
        exam_id,
        hide_official_score=hide,
        include_session_token=include_session_token,
    )


def _exam_token_header(
    x_exam_session_token: str | None = Header(
        default=None, alias=EXAM_SESSION_TOKEN_HEADER
    ),
) -> str | None:
    return x_exam_session_token


def _student_question(q: Question, index: int, rng: random.Random, shuffle_opts: bool) -> StudentQuestionResponse:
    opts = list(q.options)
    if shuffle_opts:
        opts = shuffled_options(opts, rng, lambda o: o.text)
    return StudentQuestionResponse(
        id=q.id,
        text=q.text,
        image_url=q.image_url,
        question_type=q.question_type,
        order_index=index,
        points=q.points,
        section_id=q.section_id,
        options=[
            StudentQuestionOptionResponse(id=o.id, text=o.text, image_url=o.image_url, order_index=oi)
            for oi, o in enumerate(opts)
        ],
    )


def _build_paper(
    exam: Exam, questions: list[Question], rng: random.Random, sections: list[ExamSection]
) -> list[StudentQuestionResponse]:
    ordered = paper_order(questions, sections, rng, shuffle=should_shuffle_questions(exam))
    shuffle_opts = should_shuffle_options(exam)
    return [_student_question(q, qi, rng, shuffle_opts) for qi, q in enumerate(ordered)]


def _student_paper(
    exam: Exam, questions: list[Question], attempt_id: int, sections: list[ExamSection]
) -> list[StudentQuestionResponse]:
    return _build_paper(exam, questions, random.Random(attempt_id), sections)


def _practice_paper(
    exam: Exam, questions: list[Question], attempt_id: int, sections: list[ExamSection]
) -> list[StudentQuestionResponse]:
    return _build_paper(exam, questions, random.Random(attempt_id ^ 0x5A5A5A5A), sections)


def _section_responses(sections: list[ExamSection]) -> list[ExamSectionResponse]:
    return [ExamSectionResponse.model_validate(s) for s in sections]


def _build_review_rows(
    exam: Exam,
    questions_list: list[Question],
    attempt_id: int,
    selected_by_q: dict[int, list[int]],
    *,
    practice_order: bool = False,
    text_by_q: dict[int, str] | None = None,
    eval_by_q: dict[int, object] | None = None,
    sections: list[ExamSection] | None = None,
) -> list[ExamReviewQuestion]:
    questions_by_id = {q.id: q for q in questions_list}
    texts = text_by_q or {}
    evals = eval_by_q or {}
    parts = sections or []
    build = _practice_paper if practice_order else _student_paper
    paper = build(exam, questions_list, attempt_id, parts)
    answered = answered_question_ids(questions_by_id, selected_by_q, texts)
    skipped = uncounted_question_ids(questions_by_id, answered, scoring_rules(exam, parts))
    rows = [
        review_question_row(
            questions_by_id[sq.id],
            sq.order_index,
            selected_by_q.get(sq.id, []),
            texts.get(sq.id),
            evals.get(sq.id),  # type: ignore[arg-type]
        )
        for sq in paper
    ]
    for row in rows:
        row.section_id = questions_by_id[row.id].section_id
        row.counted = row.id not in skipped
    return rows


async def _load_exam_questions(exam_id: int, db: AsyncSession) -> list[Question]:
    result = await db.execute(
        select(Question)
        .options(selectinload(Question.options))
        .where(Question.exam_id == exam_id)
        .order_by(Question.order_index, Question.id)
    )
    return list(result.scalars().all())


async def _ensure_attempt_started(
    session: ExamSession,
    user: User,
    db: AsyncSession,
    provided_token: str | None = None,
) -> StudentExamAttempt:
    exam = session.exam
    attempt_result = await db.execute(
        select(StudentExamAttempt).where(
            StudentExamAttempt.exam_session_id == session.id,
            StudentExamAttempt.student_id == user.id,
        )
    )
    attempt = attempt_result.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if not attempt:
        attempt = StudentExamAttempt(
            exam_session_id=session.id,
            student_id=user.id,
            session_token=new_exam_session_token(),
        )
        db.add(attempt)
    if attempt.submitted_at and not attempt.can_resubmit:
        raise HTTPException(status_code=400, detail="כבר הוגש")
    if session.integrity_mode_enabled and not attempt.rules_accepted_at:
        raise HTTPException(status_code=400, detail="יש לאשר את כללי המבחן")
    starting = not attempt.started_at or attempt.can_resubmit
    if starting:
        await _start_attempt_clock(attempt, exam, session, now, db)
    bind_exam_session_token(
        session, attempt, provided_token, starting_fresh=starting
    )
    await db.flush()
    return attempt


async def _start_attempt_clock(attempt, exam, session, now, db) -> None:
    if attempt.can_resubmit:
        await restart_resubmit_attempt(attempt, db)
    attempt.started_at = now
    attempt.expires_at = None if is_tirgoul(exam) or is_task(exam) else now + timedelta(minutes=exam.duration_minutes)
    attempt.can_resubmit = False
    if not session.integrity_mode_enabled:
        attempt.session_token = new_exam_session_token()


@router.post("", response_model=ExamResponse)
async def create_exam(
    body: ExamCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    catalog = await db.get(CourseCatalog, body.catalog_course_id)
    if not catalog:
        raise HTTPException(status_code=404, detail="קורס קטלוג לא נמצא")
    if user.role == UserRole.TEACHER and catalog.teacher_id != user.id:
        raise HTTPException(status_code=403, detail="אין הרשאה")
    if body.kind == ExamKind.TASK and user.role == UserRole.STUDENT:
        raise HTTPException(status_code=403, detail="אין הרשאה")
    private_owner = await prepare_student_create(body, catalog, user, db)
    body.scope_teacher_id = enforce_teacher_scope_id(user, body.scope_teacher_id)
    if body.scope_teacher_id is not None and user.role == UserRole.TEACHER and body.scope_teacher_id != user.id:
        raise HTTPException(status_code=403, detail="לא ניתן להגביל למורה אחר")
    exam = Exam(
        catalog_course_id=body.catalog_course_id,
        title=body.title,
        description=body.description,
        duration_minutes=body.duration_minutes,
        shuffle_questions=body.shuffle_questions,
        shuffle_options=body.shuffle_options,
        show_detailed_correction=body.show_detailed_correction,
        ai_tutor_enabled=body.ai_tutor_enabled,
        warning_minutes=body.warning_minutes,
        auto_submit_on_timeout=body.auto_submit_on_timeout,
        default_multiple_scoring=body.default_multiple_scoring,
        is_tirgoul=body.is_tirgoul and body.kind != ExamKind.TASK,
    )
    if body.kind == ExamKind.TASK:
        apply_task_kind(exam)
    else:
        apply_exam_kind(exam, body.is_tirgoul)
    apply_scope_fields(exam, body, user.id)
    exam.private_student_id = private_owner
    db.add(exam)
    await db.flush()
    if body.offering_id:
        offering = await db.get(CourseOffering, body.offering_id)
        if offering and offering.catalog_course_id == exam.catalog_course_id:
            await ensure_draft_session(exam.id, offering.id, db)
            await open_tirgoul_sessions_if_ready(exam, db)
    await db.commit()
    await db.refresh(exam)
    names = await load_scope_teacher_names(db, [exam])
    return _exam_response(exam, 0, names, can_delete=True)


@router.get("/catalog/{catalog_course_id}", response_model=list[ExamResponse])
async def list_catalog_exams(
    catalog_course_id: int,
    offering_id: int | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    catalog = await db.get(CourseCatalog, catalog_course_id)
    if not catalog:
        raise HTTPException(status_code=404, detail="קורס קטלוג לא נמצא")
    if user.role == UserRole.STUDENT and catalog.owner_student_id != user.id:
        raise HTTPException(status_code=403, detail="אין הרשאה")
    if user.role == UserRole.TEACHER and not teacher_owns_catalog(catalog, user):
        raise HTTPException(status_code=403, detail="אין הרשאה")

    q = select(Exam).where(
        Exam.catalog_course_id == catalog_course_id,
        Exam.private_student_id.is_(None),
    )
    if user.role == UserRole.TEACHER:
        q = q.where(scope_teacher_filter(Exam, user.id))
    result = await db.execute(q)
    exams = list(result.scalars().all())

    if offering_id is not None:
        offering = await db.get(CourseOffering, offering_id)
        if offering and offering.catalog_course_id == catalog_course_id:
            exams = [e for e in exams if catalog_item_matches_offering(e, offering)]
            exams = without_excluded(exams, await excluded_exam_ids(db, offering.id))

    names = await load_scope_teacher_names(db, exams)
    delete_map = await exams_can_delete_map([e.id for e in exams], db)
    counts = await display_counts_by_exam(exams, db)
    return [
        _exam_response(exam, counts.get(exam.id, 0), names, can_delete=delete_map.get(exam.id, True))
        for exam in exams
    ]


@router.get(
    "/sessions/offering/{offering_id}/student-board",
    response_model=StudentOfferingExamsBoard,
)
async def student_offering_exams_board(
    offering_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    loaded = await _load_student_offering_enrollment(offering_id, user, db)
    if not loaded:
        raise HTTPException(status_code=404, detail="קורס לא נמצא")
    offering, enrollment = loaded
    offering_resp = offering_to_response(offering, enrollment_status=enrollment.status)
    rows: list[StudentExamSessionRow] = []
    if enrollment.status == EnrollmentStatus.APPROVED:
        q = (
            select(ExamSession)
            .options(
                selectinload(ExamSession.exam),
                selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course),
            )
            .where(ExamSession.offering_id == offering_id)
            .where(student_visible_sessions_clause(user.id))
            .order_by(ExamSession.created_at.desc())
        )
        sessions = list((await db.execute(q)).scalars().all())
        rows = await build_student_session_rows(sessions, user.id, db)
    return StudentOfferingExamsBoard(offering=offering_resp, sessions=rows)


@router.get(
    "/sessions/mine/student-board",
    response_model=list[StudentExamSessionRow],
)
async def student_my_exams_board(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    sessions = await load_student_exam_sessions(user, db)
    return await build_student_session_rows(sessions, user.id, db)


async def _catalog_exams_for_offering(
    offering: CourseOffering, user: User, db: AsyncSession
) -> list[ExamResponse]:
    q = select(Exam).where(
        Exam.catalog_course_id == offering.catalog_course_id,
        Exam.private_student_id.is_(None),
    )
    if user.role == UserRole.TEACHER:
        q = q.where(scope_teacher_filter(Exam, offering.teacher_id))
    result = await db.execute(q)
    exams = list(result.scalars().all())
    exams = [e for e in exams if catalog_item_matches_offering(e, offering)]
    exams = without_excluded(exams, await excluded_exam_ids(db, offering.id))
    names = await load_scope_teacher_names(db, exams)
    delete_map = await exams_can_delete_map([e.id for e in exams], db)
    counts = await display_counts_by_exam(exams, db)
    return [
        _exam_response(exam, counts.get(exam.id, 0), names, can_delete=delete_map.get(exam.id, True))
        for exam in exams
    ]


@router.get(
    "/sessions/offering/{offering_id}/teacher-board",
    response_model=TeacherOfferingExamsBoard,
)
async def teacher_offering_exams_board(
    offering_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER)),
):
    offering_row = await db.execute(
        select(CourseOffering)
        .options(*offering_eager_options())
        .where(CourseOffering.id == offering_id, offering_managed_by_clause(user.id))
    )
    offering = offering_row.scalar_one_or_none()
    if not offering:
        raise HTTPException(status_code=404, detail="קורס לא נמצא")
    session_rows = await db.execute(
        select(ExamSession)
        .options(
            selectinload(ExamSession.exam),
            selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course),
        )
        .where(ExamSession.offering_id == offering_id)
        .where(class_sessions_clause())
        .order_by(ExamSession.created_at.desc())
    )
    sessions = list(session_rows.scalars().all())
    return TeacherOfferingExamsBoard(
        offering=offering_to_response(offering, include_join_link=True),
        exams=await _catalog_exams_for_offering(offering, user, db),
        sessions=await sessions_to_responses(sessions, db),
    )


@router.get("/sessions/offering/{offering_id}", response_model=list[ExamSessionResponse])
async def list_offering_exam_sessions(
    offering_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    offering = await db.get(CourseOffering, offering_id)
    if not offering:
        raise HTTPException(status_code=404, detail="קורס לא נמצא")
    if user.role == UserRole.TEACHER and not await is_offering_member(db, offering_id, user.id):
        raise HTTPException(status_code=403, detail="אין הרשאה")
    if user.role == UserRole.STUDENT:
        approved = await db.execute(
            select(CourseEnrollment).where(
                CourseEnrollment.offering_id == offering_id,
                CourseEnrollment.student_id == user.id,
                CourseEnrollment.status == EnrollmentStatus.APPROVED,
            )
        )
        if not approved.scalar_one_or_none():
            return []
    q = (
        select(ExamSession)
        .options(
            selectinload(ExamSession.exam),
            selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course),
        )
        .where(ExamSession.offering_id == offering_id)
    )
    if user.role == UserRole.STUDENT:
        q = q.where(student_visible_sessions_clause(user.id))
    else:
        q = q.where(class_sessions_clause())
    q = q.order_by(ExamSession.created_at.desc())
    sessions = (await db.execute(q)).scalars().all()
    return await sessions_to_responses(list(sessions), db)


@router.get("/sessions/mine", response_model=list[ExamSessionResponse])
async def list_my_exam_sessions(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.role == UserRole.TEACHER:
        result = await db.execute(
            select(ExamSession)
            .join(CourseOffering)
            .options(
                selectinload(ExamSession.exam),
                selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course),
            )
            .where(offering_managed_by_clause(user.id))
            .where(class_sessions_clause())
            .order_by(ExamSession.created_at.desc())
        )
    elif user.role == UserRole.STUDENT:
        result = await db.execute(
            select(ExamSession)
            .join(CourseOffering)
            .join(CourseEnrollment)
            .options(
                selectinload(ExamSession.exam),
                selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course),
            )
            .where(
                CourseEnrollment.student_id == user.id,
                CourseEnrollment.status == EnrollmentStatus.APPROVED,
                CourseEnrollment.offering_id == ExamSession.offering_id,
                student_visible_sessions_clause(user.id),
            )
            .order_by(ExamSession.created_at.desc())
        )
    else:
        return []
    sessions = list(result.scalars().unique().all())
    return await sessions_to_responses(sessions, db)


@router.patch("/{exam_id}", response_model=ExamResponse)
async def update_exam(
    exam_id: int,
    body: ExamUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    exam = await _get_teacher_exam(exam_id, user, db)
    data = body.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(status_code=400, detail="אין שדות לעדכון")
    scope_keys = {"scope_teacher_id", "scope_academic_year", "scope_semester", "scope_group_name"}
    # Titre et tuteur IA (affecte seulement l'après-correction) restent modifiables sur une מטלה active.
    non_title = [k for k in data if k not in ("title", "ai_tutor_enabled")]
    if non_title and await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    if "scope_teacher_id" in data:
        data["scope_teacher_id"] = enforce_teacher_scope_id(user, data["scope_teacher_id"])
    if (
        data.get("scope_teacher_id") is not None
        and user.role == UserRole.TEACHER
        and data["scope_teacher_id"] != user.id
    ):
        raise HTTPException(status_code=403, detail="לא ניתן להגביל למורה אחר")
    for key, value in data.items():
        setattr(exam, key, value)
    apply_exam_kind(exam, exam.is_tirgoul)
    await db.commit()
    await db.refresh(exam)
    cnt = await db.scalar(
        select(func.count()).select_from(Question).where(Question.exam_id == exam_id)
    )
    names = await load_scope_teacher_names(db, [exam])
    can_delete = await exam_delete_allowed(exam, db)
    return _exam_response(exam, cnt or 0, names, can_delete=can_delete)


@router.post("/{exam_id}/duplicate", response_model=ExamResponse)
async def copy_exam(
    exam_id: int,
    body: ExamDuplicateRequest | None = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    source = await _get_teacher_exam(exam_id, user, db)
    body = body or ExamDuplicateRequest()
    title = (body.title or "").strip() or f"{source.title} (עותק)"
    copy = await duplicate_exam(
        source, title, user.id, db, bind_teacher_scope=user.role != UserRole.STUDENT
    )
    await db.commit()
    await db.refresh(copy)
    cnt = await db.scalar(
        select(func.count()).select_from(Question).where(Question.exam_id == copy.id)
    )
    names = await load_scope_teacher_names(db, [copy])
    return _exam_response(copy, cnt or 0, names, can_delete=True)


@router.post("/{exam_id}/attach-offering", response_model=ExamResponse)
async def attach_exam_to_offering(
    exam_id: int,
    body: ExamSessionActivate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    _refuse_student_class_action(user)
    exam = await _get_teacher_exam(exam_id, user, db)
    if await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    offering = await db.get(CourseOffering, body.offering_id)
    if not offering:
        raise HTTPException(status_code=404, detail="קורס לא נמצא")
    if user.role == UserRole.TEACHER and not await is_offering_member(db, body.offering_id, user.id):
        raise HTTPException(status_code=403, detail="אין הרשאה")
    if offering.catalog_course_id != exam.catalog_course_id:
        raise HTTPException(status_code=400, detail="הרצת קורס לא תואמת למטלה")
    if not catalog_item_visible_to_teacher(exam, offering.teacher_id):
        raise HTTPException(status_code=403, detail="אין הרשאה למטלה זו")
    if not catalog_item_matches_offering(exam, offering):
        widen_scope_for_offering(exam, offering)
    await assert_not_excluded(db, exam_id, offering.id)
    if not catalog_item_matches_offering(exam, offering):
        raise HTTPException(status_code=400, detail="לא ניתן להוסיף מטלה זו לקבוצה")
    await ensure_draft_session(exam_id, body.offering_id, db)
    await open_tirgoul_sessions_if_ready(exam, db)
    await open_task_sessions_if_ready(exam, db)
    await db.commit()
    await db.refresh(exam)
    cnt = await db.scalar(
        select(func.count()).select_from(Question).where(Question.exam_id == exam_id)
    )
    names = await load_scope_teacher_names(db, [exam])
    can_delete = await exam_delete_allowed(exam, db)
    return _exam_response(exam, cnt or 0, names, can_delete=can_delete)


@router.delete("/{exam_id}/offerings/{offering_id}", status_code=204)
async def remove_exam_from_offering(
    exam_id: int,
    offering_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    _refuse_student_class_action(user)
    exam = await _get_teacher_exam(exam_id, user, db)
    offering = await db.get(CourseOffering, offering_id)
    if not offering:
        raise HTTPException(status_code=404, detail="קורס לא נמצא")
    if user.role == UserRole.TEACHER and not await is_offering_member(db, offering_id, user.id):
        raise HTTPException(status_code=403, detail="אין הרשאה")
    await remove_exam_from_group(exam, offering, db)
    await db.commit()


@router.patch("/{exam_id}/student-visibility", response_model=ExamResponse)
async def set_exam_student_visibility(
    exam_id: int,
    body: ExamStudentVisibilityUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN)),
):
    exam = await _get_teacher_exam(exam_id, user, db)
    exam.hidden_from_students = body.hidden_from_students
    await db.commit()
    await db.refresh(exam)
    return await _exam_response_for(exam, db)


async def _exam_response_for(exam: Exam, db: AsyncSession) -> ExamResponse:
    cnt = await db.scalar(select(func.count()).select_from(Question).where(Question.exam_id == exam.id))
    names = await load_scope_teacher_names(db, [exam])
    can_delete = await exam_delete_allowed(exam, db)
    return _exam_response(exam, cnt or 0, names, can_delete=can_delete)


@router.delete("/{exam_id}", status_code=204)
async def delete_exam(
    exam_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    exam = await _get_teacher_exam(exam_id, user, db)
    if not await exam_delete_allowed(exam, db):
        raise HTTPException(status_code=400, detail="לא ניתן למחוק — המטלה הופעלה בעבר")
    await delete_exam_cascade(exam_id, db)
    await db.commit()


@router.get("/{exam_id}", response_model=ExamDetailResponse)
async def get_exam_detail(
    exam_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    exam = await _get_teacher_exam(exam_id, user, db)
    q_result = await db.execute(
        select(Question)
        .options(selectinload(Question.options))
        .where(Question.exam_id == exam_id)
        .order_by(Question.order_index, Question.id)
    )
    questions = q_result.scalars().all()
    names = await load_scope_teacher_names(db, [exam])
    editable = not await exam_has_active_sessions(exam_id, db)
    can_delete = await exam_delete_allowed(exam, db)
    catalog = await db.get(CourseCatalog, exam.catalog_course_id)
    item_count = len(await list_steps(exam_id, db)) if is_task(exam) else len(questions)
    return ExamDetailResponse(
        **_exam_response(exam, item_count, names, can_delete=can_delete).model_dump(),
        catalog_course_name=catalog.name if catalog else "",
        questions=[QuestionResponse.model_validate(q) for q in questions],
        sections=_section_responses(await list_sections(exam_id, db)),
        is_editable=editable,
    )


async def _task_pdf_response(exam: Exam, exam_id: int, db: AsyncSession) -> Response:
    steps = await list_steps(exam_id, db)
    if not steps:
        raise HTTPException(status_code=400, detail="אין תת-משימות במשימה")
    catalog = await db.get(CourseCatalog, exam.catalog_course_id)
    course_name = catalog.name if catalog else ""
    try:
        pdf_bytes = build_task_pdf_bytes(exam, steps, course_name)
    except FileNotFoundError:
        raise HTTPException(status_code=503, detail="לא ניתן ליצור PDF — חסרה גופן במערכת") from None
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": pdf_content_disposition(exam)},
    )


@router.get("/{exam_id}/pdf")
async def download_exam_pdf(
    exam_id: int,
    include_answers: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    """Ancien export (sans dialogue) : entête par défaut, en couleur."""
    exam = await _get_teacher_exam(exam_id, user, db)
    return await _exam_pdf_response(exam, db, include_answers=include_answers)


@router.post("/{exam_id}/pdf")
async def export_exam_pdf(
    exam_id: int,
    body: ExamPdfExportBody,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    """Export depuis le dialogue : entête (envoyée ou enregistrée), corrigé, couleur ou noir et blanc."""
    exam = await _get_teacher_exam(exam_id, user, db)
    if body.header is None:
        header, logo = await resolve_exam_header(exam, user, db)
    else:
        header, logo = body.header, await template_logo(user, db)
    return await _exam_pdf_response(
        exam,
        db,
        include_answers=body.include_answers,
        color=body.color,
        header=header,
        logo=logo if header.show_logo else None,
    )


async def _exam_pdf_response(
    exam: Exam,
    db: AsyncSession,
    *,
    include_answers: bool,
    color: bool = True,
    header: PdfHeaderFields | None = None,
    logo: Path | None = None,
) -> Response:
    if is_task(exam):
        return await _task_pdf_response(exam, exam.id, db)
    q_result = await db.execute(
        select(Question)
        .options(selectinload(Question.options))
        .where(Question.exam_id == exam.id)
        .order_by(Question.order_index, Question.id)
    )
    questions = q_result.scalars().all()
    if not questions:
        raise HTTPException(status_code=400, detail="אין שאלות במטלה")
    catalog = await db.get(CourseCatalog, exam.catalog_course_id)
    course_name = catalog.name if catalog else ""
    try:
        pdf_bytes = build_exam_pdf_bytes(
            exam,
            questions,
            course_name,
            include_answers=include_answers,
            sections=await list_sections(exam.id, db),
            header=header,
            color=color,
            logo=logo,
        )
    except FileNotFoundError:
        raise HTTPException(status_code=503, detail="לא ניתן ליצור PDF — חסרה גופן במערכת")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": pdf_content_disposition(exam)},
    )


@router.post("/{exam_id}/questions/import", response_model=QuestionsImportResponse)
async def import_questions(
    exam_id: int,
    body: QuestionsImportRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    exam = await _get_teacher_exam(exam_id, user, db)
    if await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    if body.questions_language is not None:
        exam.questions_language = body.questions_language

    start_idx = await next_question_order_index(exam_id, db)
    created: list[Question] = []
    for i, q in enumerate(body.questions):
        validate_question_body(q, i)
        question = await persist_question(exam_id, q, start_idx + i, db)
        created.append(question)

    await db.commit()
    out: list[QuestionResponse] = []
    for question in created:
        result = await db.execute(
            select(Question)
            .options(selectinload(Question.options))
            .where(Question.id == question.id)
        )
        out.append(QuestionResponse.model_validate(result.scalar_one()))
    return QuestionsImportResponse(imported_count=len(out), questions=out)


@router.post("/{exam_id}/questions/generate", response_model=GeminiGenerateQuestionsResponse)
async def generate_questions_draft(
    exam_id: int,
    body: GeminiGenerateQuestionsRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    exam = await _get_teacher_exam(exam_id, user, db)
    if await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    raw_text = await generate_exam_questions_text(body.series, exam.title, user=user)
    return GeminiGenerateQuestionsResponse(raw_text=raw_text)


@router.post("/{exam_id}/questions", response_model=QuestionResponse)
async def add_question(
    exam_id: int,
    body: QuestionCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    exam = await _get_teacher_exam(exam_id, user, db)
    if await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    order_index = body.order_index if body.order_index else await next_question_order_index(exam_id, db)
    validate_question_body(body, 0)
    question = await persist_question(exam_id, body, order_index, db)
    await db.commit()
    result = await db.execute(
        select(Question).options(selectinload(Question.options)).where(Question.id == question.id)
    )
    q = result.scalar_one()
    return QuestionResponse.model_validate(q)


@router.put("/{exam_id}/questions/reorder", response_model=ExamDetailResponse)
async def reorder_exam_questions(
    exam_id: int,
    body: QuestionsReorderRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    await _get_teacher_exam(exam_id, user, db)
    if await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    await reorder_questions(exam_id, body.question_ids, db)
    await db.commit()
    return await get_exam_detail(exam_id, db, user)


@router.patch("/{exam_id}/questions/{question_id}", response_model=QuestionResponse)
async def edit_question(
    exam_id: int,
    question_id: int,
    body: QuestionUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    await _get_teacher_exam(exam_id, user, db)
    if await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    await update_question(exam_id, question_id, body, db)
    await db.commit()
    q = await load_question_with_options(db, question_id)
    return QuestionResponse.model_validate(q)


@router.post("/{exam_id}/answer-key", response_model=AnswerKeyUpdateResponse)
async def update_answer_key(
    exam_id: int,
    body: AnswerKeyUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    await _get_teacher_exam(exam_id, user, db)
    if await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    updated = await apply_answer_key_and_regrade(exam_id, body.questions, db)
    await db.commit()
    return updated


@router.delete("/{exam_id}/questions/{question_id}", status_code=204)
async def remove_question(
    exam_id: int,
    question_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    await _get_teacher_exam(exam_id, user, db)
    if await exam_has_active_sessions(exam_id, db):
        raise HTTPException(status_code=400, detail="לא ניתן לערוך מבחן פעיל")
    await delete_question(exam_id, question_id, db)
    await db.commit()


@router.post("/{exam_id}/activate", response_model=ExamSessionResponse)
async def activate_exam(
    exam_id: int,
    body: ExamSessionActivate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER)),
):
    exam = await db.get(Exam, exam_id)
    if not exam:
        raise HTTPException(status_code=404, detail="מטלה לא נמצאה")
    if is_tirgoul(exam) or is_task(exam):
        raise HTTPException(status_code=400, detail="יש לשלוח תרגול או משימה לתלמידים מכפתור השליחה")
    offering = await db.execute(
        select(CourseOffering)
        .options(selectinload(CourseOffering.catalog_course))
        .where(
            CourseOffering.id == body.offering_id,
            offering_managed_by_clause(user.id),
            CourseOffering.catalog_course_id == exam.catalog_course_id,
        )
    )
    offering_obj = offering.scalar_one_or_none()
    if not offering_obj:
        raise HTTPException(status_code=400, detail="הרצת קורס לא תואמת למטלה")
    if not catalog_item_visible_to_teacher(exam, offering_obj.teacher_id):
        raise HTTPException(status_code=403, detail="אין הרשאה להפעיל מבחן זה")
    if not catalog_item_matches_offering(exam, offering_obj):
        raise HTTPException(status_code=400, detail="המטלה לא מיועדת להרצה זו (היקף/הרשאות)")
    await assert_not_excluded(db, exam_id, offering_obj.id)

    result = await db.execute(
        select(ExamSession).where(
            ExamSession.exam_id == exam_id,
            ExamSession.offering_id == body.offering_id,
        )
    )
    session = result.scalar_one_or_none()
    if not session:
        session = ExamSession(
            exam_id=exam_id,
            offering_id=body.offering_id,
            status=ExamStatus.DRAFT,
        )
        db.add(session)
    elif session.status != ExamStatus.DRAFT:
        raise HTTPException(status_code=400, detail="המבחן כבר הופעל")
    if body.duration_minutes is not None:
        exam.duration_minutes = body.duration_minutes
    if body.warning_minutes is not None:
        exam.warning_minutes = body.warning_minutes
    if body.auto_submit_on_timeout is not None:
        exam.auto_submit_on_timeout = body.auto_submit_on_timeout
    session.status = ExamStatus.ACTIVE
    session.activated_at = datetime.now(timezone.utc)
    session.integrity_mode_enabled = integrity_on_activate(exam)
    await db.flush()

    enrollments = await db.execute(
        select(CourseEnrollment).where(
            CourseEnrollment.offering_id == body.offering_id,
            CourseEnrollment.status == EnrollmentStatus.APPROVED,
        )
    )
    for enr in enrollments.scalars().all():
        db.add(
            Notification(
                user_id=enr.student_id,
                type=NotificationType.EXAM_AVAILABLE,
                title="מבחן חדש זמין",
                body=exam.title,
                related_exam_id=exam.id,
                related_offering_id=body.offering_id,
            )
        )
    await db.commit()
    await db.refresh(session)
    cnt = await db.scalar(
        select(func.count()).select_from(Question).where(Question.exam_id == exam.id)
    )
    result = await db.execute(
        select(ExamSession)
        .options(
            selectinload(ExamSession.exam),
            selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course),
        )
        .where(ExamSession.id == session.id)
    )
    return _session_response(result.scalar_one(), cnt or 0)


@router.get("/sessions/{session_id}/results", response_model=ExamSessionResultsResponse)
async def get_session_results(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER, UserRole.ADMIN, UserRole.STUDENT)),
):
    _refuse_student_class_action(user)
    if user.role == UserRole.TEACHER:
        session = await _get_teacher_session(session_id, user, db)
    else:
        result = await db.execute(
            select(ExamSession)
            .options(
                selectinload(ExamSession.exam),
                selectinload(ExamSession.offering).selectinload(CourseOffering.catalog_course),
            )
            .where(ExamSession.id == session_id)
        )
        session = result.scalar_one_or_none()
        if not session or session.exam.private_student_id is not None:
            raise HTTPException(status_code=404, detail="מפגש מטלה לא נמצא")

    enrollments = (
        await db.execute(
            select(CourseEnrollment)
            .options(selectinload(CourseEnrollment.student))
            .where(
                CourseEnrollment.offering_id == session.offering_id,
                CourseEnrollment.status == EnrollmentStatus.APPROVED,
            )
            .order_by(CourseEnrollment.id)
        )
    ).scalars().all()

    attempts = (
        await db.execute(
            select(StudentExamAttempt).where(StudentExamAttempt.exam_session_id == session_id)
        )
    ).scalars().all()
    attempt_by_student = {a.student_id: a for a in attempts}

    rows: list[StudentExamResultRow] = []
    for enr in enrollments:
        student = enr.student
        attempt = attempt_by_student.get(student.id)
        if attempt is None:
            status = "not_started"
        elif attempt.submitted_at is not None:
            status = "submitted"
        elif attempt.started_at is not None:
            status = "in_progress"
        else:
            status = "not_started"
        integrity_stats = None
        if session.integrity_mode_enabled and attempt:
            integrity_stats = (attempt.focus_loss_count, attempt.total_hidden_seconds)
        rows.append(
            StudentExamResultRow(
                student_id=student.id,
                student_name=student.full_name,
                student_number=student.student_id,
                attempt_id=attempt.id if attempt else None,
                started_at=attempt.started_at if attempt else None,
                submitted_at=attempt.submitted_at if attempt else None,
                score=attempt.score if attempt else None,
                max_score=attempt.max_score if attempt else None,
                status=status,
                focus_loss_count=integrity_stats[0] if integrity_stats else None,
                total_hidden_seconds=integrity_stats[1] if integrity_stats else None,
            )
        )

    rows.sort(key=lambda r: (r.status != "submitted", r.student_name))
    offering = session.offering
    catalog_name = offering.catalog_course.name if offering.catalog_course else ""
    offering_label = f"{catalog_name} — {offering.group_name} ({offering.academic_year}, סמסטר {offering.semester})"
    can_correct = not await exam_has_active_sessions(session.exam_id, db)

    return ExamSessionResultsResponse(
        session_id=session.id,
        exam_id=session.exam_id,
        exam_title=session.exam.title,
        offering_label=offering_label,
        integrity_mode_enabled=session.integrity_mode_enabled,
        can_correct_answer_key=can_correct and not is_task(session.exam),
        results_published=session.results_published,
        kind=exam_kind_value(session.exam),
        results=rows,
    )


@router.post("/sessions/{session_id}/close", response_model=ExamSessionResponse)
async def close_exam_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER)),
):
    session = await _get_teacher_session(session_id, user, db)
    if is_tirgoul(session.exam):
        raise HTTPException(status_code=400, detail="תרגול נשאר פתוח")
    if session.status == ExamStatus.DRAFT:
        raise HTTPException(status_code=400, detail="המבחן לא הופעל")
    if session.results_published:
        raise HTTPException(status_code=400, detail="התוצאות כבר פורסמו")
    session.status = ExamStatus.CLOSED
    if not session.closed_at:
        session.closed_at = datetime.now(timezone.utc)
    session.results_published = True
    await db.commit()
    cnt = await db.scalar(
        select(func.count()).select_from(Question).where(Question.exam_id == session.exam_id)
    )
    return _session_response(session, cnt or 0)


@router.post("/sessions/{session_id}/deactivate", response_model=ExamSessionResponse)
async def deactivate_exam_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER)),
):
    """Ferme les nouvelles soumissions ; les élèves déjà en cours peuvent encore rendre."""
    session = await _get_teacher_session(session_id, user, db)
    if is_tirgoul(session.exam):
        raise HTTPException(status_code=400, detail="תרגול נשאר פתוח")
    if session.status != ExamStatus.ACTIVE:
        raise HTTPException(status_code=400, detail="המבחן אינו פעיל")
    session.status = ExamStatus.CLOSED
    session.closed_at = datetime.now(timezone.utc)
    session.results_published = False
    await db.commit()
    cnt = await db.scalar(
        select(func.count()).select_from(Question).where(Question.exam_id == session.exam_id)
    )
    return _session_response(session, cnt or 0)


@router.post("/sessions/{session_id}/reopen", response_model=ExamSessionResponse)
async def reopen_exam_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER)),
):
    """Rouvre un mבחן fermé — seuls les élèves sans copie rendue peuvent participer."""
    session = await _get_teacher_session(session_id, user, db)
    if is_tirgoul(session.exam):
        raise HTTPException(status_code=400, detail="תרגול נשאר פתוח")
    if session.status != ExamStatus.CLOSED:
        raise HTTPException(status_code=400, detail="המבחן לא סגור")
    exam = session.exam
    session.status = ExamStatus.ACTIVE
    session.closed_at = None
    session.results_published = False
    await notify_exam_available_to_pending_students(session, exam, db)
    await db.commit()
    cnt = await db.scalar(
        select(func.count()).select_from(Question).where(Question.exam_id == session.exam_id)
    )
    return _session_response(session, cnt or 0)


async def _practice_session_response(session: ExamSession, db: AsyncSession) -> ExamSessionResponse:
    await db.commit()
    counts = await display_counts_by_exam([session.exam], db)
    return _session_response(session, counts.get(session.exam_id, 0))


@router.post("/sessions/{session_id}/deploy", response_model=ExamSessionResponse)
async def deploy_exam_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER)),
):
    session = await _get_teacher_session(session_id, user, db)
    await deploy_session(session, session.exam, db)
    return await _practice_session_response(session, db)


@router.post("/{exam_id}/deploy", response_model=ExamSessionResponse)
async def deploy_exam_to_offering(
    exam_id: int,
    body: ExamSessionActivate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER)),
):
    exam = await _get_teacher_exam(exam_id, user, db)
    offering = await _managed_offering(body.offering_id, exam, user, db)
    session = await deploy_exam_on_offering(exam, offering, db)
    session = await _get_teacher_session(session.id, user, db)
    return await _practice_session_response(session, db)


@router.post("/sessions/{session_id}/block-grading", response_model=ExamSessionResponse)
async def block_exam_grading(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.TEACHER)),
):
    session = await _get_teacher_session(session_id, user, db)
    await block_session(session, session.exam)
    return await _practice_session_response(session, db)


@router.post("/sessions/{session_id}/open", response_model=AttemptResponse)
async def open_exam_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
    provided_token: str | None = Depends(_exam_token_header),
):
    session = await _get_student_active_session(session_id, user, db)
    attempt = await _ensure_attempt_started(session, user, db, provided_token)
    await db.commit()
    await db.refresh(attempt)
    return _attempt_response(
        attempt, session.exam.id, include_session_token=session.integrity_mode_enabled
    )


@router.get("/sessions/{session_id}/take", response_model=ExamTakeResponse)
async def take_exam_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
    provided_token: str | None = Depends(_exam_token_header),
):
    session = await _get_student_session(session_id, user, db)
    exam = session.exam
    attempt_result = await db.execute(
        select(StudentExamAttempt).where(
            StudentExamAttempt.exam_session_id == session.id,
            StudentExamAttempt.student_id == user.id,
        )
    )
    existing = attempt_result.scalar_one_or_none()
    published = session.results_published
    if existing and existing.submitted_at:
        return ExamTakeResponse(
            **_take_meta(session, exam),
            attempt=_attempt_response(existing, exam.id, results_published=published, exam=exam),
            questions=[],
        )

    if not session_allows_student_work(session, existing):
        raise HTTPException(status_code=400, detail="המבחן לא פעיל")

    if rules_blocking(session, existing):
        attempt = await ensure_attempt_record(session, user, db)
        await db.commit()
        await db.refresh(attempt)
        return ExamTakeResponse(
            **_take_meta(session, exam),
            attempt=_attempt_response(attempt, exam.id, results_published=published),
            questions=[],
        )

    attempt = await _ensure_attempt_started(session, user, db, provided_token)
    attempt = await auto_submit_if_expired(attempt, session, exam, db)
    q_result = await db.execute(
        select(Question)
        .options(selectinload(Question.options))
        .where(Question.exam_id == exam.id)
        .order_by(Question.order_index, Question.id)
    )
    questions = list(q_result.scalars().all())
    sections = await list_sections(exam.id, db)
    section_rows = _section_responses(sections)
    await db.commit()
    await db.refresh(attempt)
    await db.refresh(session)
    paper = [] if attempt.submitted_at else _student_paper(exam, questions, attempt.id, sections)
    saved = [] if attempt.submitted_at else await _saved_answers_for_attempt(attempt.id, db)
    return ExamTakeResponse(
        **_take_meta(session, exam),
            attempt=_attempt_response(
                attempt,
                exam.id,
                results_published=session.results_published,
                include_session_token=session.integrity_mode_enabled
                and not attempt.submitted_at,
                exam=exam,
            ),
        questions=paper,
        sections=section_rows if paper else [],
        saved_answers=saved,
    )


@router.put("/sessions/{session_id}/answers")
async def save_session_answers(
    session_id: int,
    body: SubmitExamRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
    provided_token: str | None = Depends(_exam_token_header),
):
    session = await _get_student_session(session_id, user, db)
    attempt_result = await db.execute(
        select(StudentExamAttempt).where(
            StudentExamAttempt.exam_session_id == session.id,
            StudentExamAttempt.student_id == user.id,
        )
    )
    attempt = attempt_result.scalar_one_or_none()
    if not session_allows_student_work(session, attempt):
        raise HTTPException(status_code=400, detail="המבחן לא פעיל")
    if not attempt or not attempt.started_at:
        raise HTTPException(status_code=400, detail="לא התחלת את המטלה")
    exam = session.exam
    if session.integrity_mode_enabled and not attempt.rules_accepted_at:
        raise HTTPException(status_code=400, detail="יש לאשר את כללי המבחן")
    assert_exam_session_token(session, attempt, provided_token)
    await save_draft_answers(attempt, exam, body.answers, db)
    await db.commit()
    return {"ok": True}


@router.post("/sessions/{session_id}/accept-rules", response_model=AttemptResponse)
async def accept_exam_rules(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
    provided_token: str | None = Depends(_exam_token_header),
):
    session = await _get_student_active_session(session_id, user, db)
    attempt = await accept_rules(session, user, db)
    attempt = await _ensure_attempt_started(session, user, db, provided_token)
    await db.commit()
    await db.refresh(attempt)
    return _attempt_response(
        attempt, session.exam_id, include_session_token=True
    )


@router.post("/attempts/{attempt_id}/integrity-events", response_model=AttemptResponse)
async def log_integrity_events(
    attempt_id: int,
    body: IntegrityEventsRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
    provided_token: str | None = Depends(_exam_token_header),
):
    attempt = await get_owned_attempt(attempt_id, user, db)
    session = await db.get(ExamSession, attempt.exam_session_id)
    if not session:
        raise HTTPException(status_code=404, detail="מטלה לא נמצאה")
    assert_exam_session_token(session, attempt, provided_token)
    attempt = await record_events(attempt, session, body.events, db)
    await db.commit()
    await db.refresh(attempt)
    return _attempt_response(attempt, session.exam_id)


@router.post("/sessions/{session_id}/submit", response_model=AttemptResponse)
async def submit_exam_session(
    session_id: int,
    body: SubmitExamRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
    provided_token: str | None = Depends(_exam_token_header),
):
    result = await db.execute(
        select(ExamSession)
        .options(selectinload(ExamSession.exam))
        .where(ExamSession.id == session_id)
    )
    session = result.scalar_one_or_none()
    if not session:
        raise HTTPException(status_code=404, detail="מטלה לא נמצאה")
    exam = session.exam
    attempt_result = await db.execute(
        select(StudentExamAttempt).where(
            StudentExamAttempt.exam_session_id == session_id,
            StudentExamAttempt.student_id == user.id,
        )
    )
    attempt = attempt_result.scalar_one_or_none()
    if not attempt or not attempt.started_at:
        raise HTTPException(status_code=400, detail="לא התחלת את המטלה")
    if attempt.submitted_at:
        raise HTTPException(status_code=400, detail="כבר הוגש")
    if session.results_published:
        raise HTTPException(status_code=400, detail="המבחן נסגר")
    if not session_allows_student_work(session, attempt):
        raise HTTPException(status_code=400, detail="המבחן לא פעיל")
    if session.integrity_mode_enabled and not attempt.rules_accepted_at:
        raise HTTPException(status_code=400, detail="יש לאשר את כללי המבחן")
    assert_exam_session_token(session, attempt, provided_token)
    now = datetime.now(timezone.utc)
    if attempt.expires_at and now > as_utc(attempt.expires_at) and not exam.auto_submit_on_timeout:
        raise HTTPException(status_code=400, detail="הזמן נגמר")
    await finalize_exam_submission(attempt, session, exam, body.answers, db)
    await db.commit()
    await db.refresh(attempt)
    await db.refresh(session)
    return _attempt_response(
        attempt, exam.id, results_published=session.results_published, exam=exam
    )


@router.get("/sessions/{session_id}/review", response_model=ExamReviewResponse)
async def get_session_review(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    session = await _get_student_session(session_id, user, db)
    exam = session.exam
    attempt_result = await db.execute(
        select(StudentExamAttempt).where(
            StudentExamAttempt.exam_session_id == session.id,
            StudentExamAttempt.student_id == user.id,
        )
    )
    attempt = attempt_result.scalar_one_or_none()
    if not attempt or not attempt.submitted_at:
        raise HTTPException(status_code=400, detail="המטלה טרם הוגשה")

    published = session.results_published
    attempt_resp = _attempt_response(attempt, exam.id, results_published=published, exam=exam)
    can_show = exam.show_detailed_correction and student_sees_official_results(exam, session)
    if not can_show:
        return ExamReviewResponse(
            session_id=session.id,
            exam_title=exam.title,
            show_correction=False,
            results_published=published,
            questions_language=exam.questions_language,
            attempt=attempt_resp,
            questions=[],
        )

    questions_list = await _load_exam_questions(exam.id, db)
    answers_result = await db.execute(select(Answer).where(Answer.attempt_id == attempt.id))
    selected_by_q, text_by_q = maps_from_answer_rows(answers_result.scalars().all())
    eval_by_q = await load_evaluations_map(attempt.id, db, for_practice=False)
    sections = await list_sections(exam.id, db)
    review_rows = _build_review_rows(
        exam,
        questions_list,
        attempt.id,
        selected_by_q,
        text_by_q=text_by_q,
        eval_by_q=eval_by_q,
        sections=sections,
    )

    return ExamReviewResponse(
        session_id=session.id,
        exam_title=exam.title,
        show_correction=True,
        results_published=True,
        questions_language=exam.questions_language,
        attempt=attempt_resp,
        questions=review_rows,
        sections=_section_responses(sections),
        ai_tutor_enabled=tutor_enabled_for(exam),
    )


@router.post("/sessions/{session_id}/practice/start", response_model=AttemptResponse)
async def start_practice_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    session = await _get_student_session(session_id, user, db)
    attempt = await get_submitted_attempt(session_id, user.id, db)
    attempt = await start_practice(attempt, db)
    await db.commit()
    await db.refresh(attempt)
    return _attempt_response(
        attempt, session.exam_id, results_published=session.results_published, exam=session.exam
    )


@router.get("/sessions/{session_id}/practice/take", response_model=ExamTakeResponse)
async def take_practice_session(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    session = await _get_student_session(session_id, user, db)
    exam = session.exam
    attempt = await get_submitted_attempt(session_id, user.id, db)
    if not attempt.practice_active:
        raise HTTPException(status_code=400, detail="אין תרגול פעיל")
    questions_list = await _load_exam_questions(exam.id, db)
    saved_selected, saved_texts = await practice_answer_maps(attempt.id, db)
    sections = await list_sections(exam.id, db)
    paper = _practice_paper(exam, questions_list, attempt.id, sections)
    saved = [
        SavedAnswerDraft(
            question_id=qid,
            selected_option_ids=ids,
            text_answer=saved_texts.get(qid),
        )
        for qid, ids in saved_selected.items()
    ]
    meta = _take_meta(session, exam)
    meta["integrity_mode_enabled"] = False
    meta["auto_submit_on_timeout"] = False
    return ExamTakeResponse(
        **meta,
        attempt=_attempt_response(
            attempt, exam.id, results_published=session.results_published, exam=exam
        ),
        questions=paper,
        sections=_section_responses(sections),
        saved_answers=saved,
    )


@router.put("/sessions/{session_id}/practice/answers")
async def save_practice_session_answers(
    session_id: int,
    body: SubmitExamRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    session = await _get_student_session(session_id, user, db)
    attempt = await get_submitted_attempt(session_id, user.id, db)
    await save_practice_answers(attempt, session.exam, body.answers, db)
    await db.commit()
    return {"ok": True}


@router.post("/sessions/{session_id}/practice/submit", response_model=AttemptResponse)
async def submit_practice_session(
    session_id: int,
    body: SubmitExamRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    session = await _get_student_session(session_id, user, db)
    attempt = await get_submitted_attempt(session_id, user.id, db)
    attempt = await finalize_practice_submission(
        attempt, session.exam, body.answers, db, record_score=should_record_score(session)
    )
    await db.commit()
    await db.refresh(attempt)
    return _attempt_response(
        attempt, session.exam_id, results_published=session.results_published, exam=session.exam
    )


@router.get("/sessions/{session_id}/practice/history", response_model=list[PracticeResultResponse])
async def get_practice_history(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    attempt = await get_submitted_attempt(session_id, user.id, db)
    rows = await list_practice_results(attempt.id, db)
    return [PracticeResultResponse.model_validate(r) for r in rows]


@router.get("/sessions/{session_id}/practice/review", response_model=ExamReviewResponse)
async def get_practice_review(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    session = await _get_student_session(session_id, user, db)
    exam = session.exam
    attempt = await get_submitted_attempt(session_id, user.id, db)
    if not attempt.practice_submitted_at:
        raise HTTPException(status_code=400, detail="טרם הושלם תרגול")
    # תרגול: משוב מיידי (לא תלוי בפרסום תוצאות המבחן הרשמי)
    attempt_resp = _attempt_response(
        attempt, exam.id, results_published=session.results_published, exam=exam
    )
    if not exam.show_detailed_correction:
        return ExamReviewResponse(
            session_id=session.id,
            exam_title=exam.title,
            show_correction=False,
            results_published=session.results_published,
            questions_language=exam.questions_language,
            attempt=attempt_resp,
            questions=[],
            for_practice=True,
        )
    questions_list = await _load_exam_questions(exam.id, db)
    selected_by_q, text_by_q = await practice_answer_maps(attempt.id, db)
    eval_by_q = await load_evaluations_map(attempt.id, db, for_practice=True)
    sections = await list_sections(exam.id, db)
    review_rows = _build_review_rows(
        exam,
        questions_list,
        attempt.id,
        selected_by_q,
        practice_order=True,
        text_by_q=text_by_q,
        eval_by_q=eval_by_q,
        sections=sections,
    )
    return ExamReviewResponse(
        session_id=session.id,
        exam_title=exam.title,
        show_correction=True,
        results_published=session.results_published,
        questions_language=exam.questions_language,
        attempt=attempt_resp,
        questions=review_rows,
        sections=_section_responses(sections),
        for_practice=True,
        ai_tutor_enabled=tutor_enabled_for(exam),
    )


@router.get("/sessions/{session_id}/my-attempt", response_model=AttemptResponse | None)
async def my_session_attempt(
    session_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_roles(UserRole.STUDENT)),
):
    result = await db.execute(
        select(StudentExamAttempt)
        .options(selectinload(StudentExamAttempt.exam_session).selectinload(ExamSession.exam))
        .where(
            StudentExamAttempt.exam_session_id == session_id,
            StudentExamAttempt.student_id == user.id,
        )
    )
    attempt = result.scalar_one_or_none()
    if not attempt:
        return None
    session = attempt.exam_session
    return _attempt_response(
        attempt,
        session.exam_id,
        results_published=session.results_published,
    )
