from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import (
    ExamQuestionsLanguage,
    ExamStatus,
    ModelAnswerSource,
    MultipleScoringMode,
    QuestionType,
)


class Exam(Base):
    """Modèle d'examen rattaché au cours catalogue."""

    __tablename__ = "exams"

    id: Mapped[int] = mapped_column(primary_key=True)
    catalog_course_id: Mapped[int] = mapped_column(ForeignKey("course_catalogs.id"), index=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    scope_teacher_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    scope_academic_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    scope_semester: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    scope_group_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    title: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=45)
    shuffle_questions: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shuffle_options: Mapped[bool] = mapped_column(Boolean, nullable=False)
    show_detailed_correction: Mapped[bool] = mapped_column(Boolean, default=True)
    ai_tutor_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    warning_minutes: Mapped[int] = mapped_column(Integer, default=10)
    auto_submit_on_timeout: Mapped[bool] = mapped_column(Boolean, default=True)
    default_multiple_scoring: Mapped[MultipleScoringMode] = mapped_column(
        String(30), default=MultipleScoringMode.PROPORTIONAL
    )
    questions_language: Mapped[str] = mapped_column(
        String(2), default=ExamQuestionsLanguage.HE, server_default=ExamQuestionsLanguage.HE
    )
    is_tirgoul: Mapped[bool] = mapped_column(Boolean, default=False)
    kind: Mapped[str] = mapped_column(String(20), default="official", server_default="official")
    private_student_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    hidden_from_students: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Plafond de la note finale (ex. 102 points possibles, note limitée à 100).
    score_cap: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Champs d'entête PDF propres à cet examen (date, classe…), par-dessus le modèle de l'enseignant.
    pdf_header_overrides: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    catalog_course = relationship("CourseCatalog", back_populates="exams")
    creator = relationship("User", foreign_keys=[created_by_id])
    scope_teacher = relationship("User", foreign_keys=[scope_teacher_id])
    questions = relationship("Question", back_populates="exam", order_by="Question.order_index")
    sessions = relationship("ExamSession", back_populates="exam")


class ExamSession(Base):
    """Activation d'un examen pour une instance de cours (groupe / semestre)."""

    __tablename__ = "exam_sessions"
    __table_args__ = (UniqueConstraint("exam_id", "offering_id", name="uq_exam_offering"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"), index=True)
    offering_id: Mapped[int] = mapped_column(ForeignKey("course_offerings.id"), index=True)
    status: Mapped[ExamStatus] = mapped_column(String(20), default=ExamStatus.DRAFT, index=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    results_published: Mapped[bool] = mapped_column(Boolean, default=False)
    grading_locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    integrity_mode_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    exam = relationship("Exam", back_populates="sessions")
    offering = relationship("CourseOffering", back_populates="exam_sessions")
    attempts = relationship("StudentExamAttempt", back_populates="exam_session")


class ExamOfferingExclusion(Base):
    """L'examen catalogue reste, mais il n'apparaît plus sur ce groupe."""

    __tablename__ = "exam_offering_exclusions"
    __table_args__ = (UniqueConstraint("exam_id", "offering_id", name="uq_exam_offering_exclusion"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id", ondelete="CASCADE"), index=True)
    offering_id: Mapped[int] = mapped_column(ForeignKey("course_offerings.id", ondelete="CASCADE"), index=True)


class ExamSection(Base):
    """Partie d'un examen (חלק א', חלק ב'…) : consigne propre et règle « répondre à N questions »."""

    __tablename__ = "exam_sections"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    # None = toutes les questions de la partie comptent ; N = seules N réponses sont notées.
    required_count: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"), index=True)
    section_id: Mapped[int | None] = mapped_column(
        ForeignKey("exam_sections.id"), nullable=True, index=True
    )
    text: Mapped[str] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    question_type: Mapped[QuestionType] = mapped_column(String(20))
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    points: Mapped[float] = mapped_column(Float, default=1.0)
    multiple_scoring_mode: Mapped[MultipleScoringMode | None] = mapped_column(String(30), nullable=True)
    model_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    model_answer_source: Mapped[ModelAnswerSource | None] = mapped_column(String(20), nullable=True)
    # Solution du générateur + raisonnement de la double vérification : contexte du tuteur, jamais montré tel quel.
    ai_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    exam = relationship("Exam", back_populates="questions")
    options = relationship("QuestionOption", back_populates="question", order_by="QuestionOption.order_index")


class QuestionOption(Base):
    __tablename__ = "question_options"

    id: Mapped[int] = mapped_column(primary_key=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), index=True)
    text: Mapped[str] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0)

    question = relationship("Question", back_populates="options")


class StudentExamAttempt(Base):
    __tablename__ = "student_exam_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_session_id: Mapped[int] = mapped_column(ForeignKey("exam_sessions.id"), index=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    progress_index: Mapped[int] = mapped_column(Integer, default=0)
    session_token: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    can_resubmit: Mapped[bool] = mapped_column(Boolean, default=False)
    practice_active: Mapped[bool] = mapped_column(Boolean, default=False)
    practice_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    practice_max_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    practice_submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    warning_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    rules_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    focus_loss_count: Mapped[int] = mapped_column(Integer, default=0)
    total_hidden_seconds: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    exam_session = relationship("ExamSession", back_populates="attempts")
    answers = relationship("Answer", back_populates="attempt")
    practice_answers = relationship("PracticeAnswer", back_populates="attempt")
    practice_results = relationship("ExamPracticeResult", back_populates="attempt")
    integrity_events = relationship("AttemptIntegrityEvent", back_populates="attempt")
    open_evaluations = relationship("OpenAnswerEvaluation", back_populates="attempt")


class AttemptIntegrityEvent(Base):
    __tablename__ = "attempt_integrity_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("student_exam_attempts.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(32))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)

    attempt = relationship("StudentExamAttempt", back_populates="integrity_events")


class PracticeAnswer(Base):
    """Réponses temporaires d'une session de révision (non comptées en note finale)."""

    __tablename__ = "practice_answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("student_exam_attempts.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    selected_option_ids: Mapped[list] = mapped_column(JSONB, default=list)

    text_answer: Mapped[str | None] = mapped_column(Text, nullable=True)

    attempt = relationship("StudentExamAttempt", back_populates="practice_answers")


class ExamPracticeResult(Base):
    """Note enregistrée à chaque fin de תרגול (historique de progression)."""

    __tablename__ = "exam_practice_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("student_exam_attempts.id"), index=True)
    score: Mapped[float] = mapped_column(Float)
    max_score: Mapped[float] = mapped_column(Float)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    attempt = relationship("StudentExamAttempt", back_populates="practice_results")


class Answer(Base):
    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("student_exam_attempts.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    selected_option_ids: Mapped[list] = mapped_column(JSONB, default=list)
    text_answer: Mapped[str | None] = mapped_column(Text, nullable=True)

    attempt = relationship("StudentExamAttempt", back_populates="answers")


class QuestionAiExplanation(Base):
    __tablename__ = "question_ai_explanations"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id",
            "question_id",
            "language",
            "for_practice",
            name="uq_question_ai_explanations_attempt_question_lang_practice",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("student_exam_attempts.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), index=True)
    language: Mapped[str] = mapped_column(String(2), index=True)
    for_practice: Mapped[bool] = mapped_column(Boolean, default=False)
    explanation: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class OpenAnswerEvaluation(Base):
    """Appréciation IA d'une réponse ouverte, par élève (tentative)."""

    __tablename__ = "open_answer_evaluations"
    __table_args__ = (
        UniqueConstraint(
            "attempt_id",
            "question_id",
            "for_practice",
            name="uq_open_eval_attempt_question_practice",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    attempt_id: Mapped[int] = mapped_column(ForeignKey("student_exam_attempts.id"), index=True)
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"), index=True)
    for_practice: Mapped[bool] = mapped_column(Boolean, default=False)
    language: Mapped[str] = mapped_column(String(2))
    appreciation: Mapped[str] = mapped_column(Text)
    suggested_score: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    attempt = relationship("StudentExamAttempt", back_populates="open_evaluations")
