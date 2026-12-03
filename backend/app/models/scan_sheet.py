from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ExamScanSheet(Base):
    """Feuille de réponses scannée : lue dans le navigateur, revue puis validée par l'enseignant."""

    __tablename__ = "exam_scan_sheets"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("exam_paper_versions.id"), index=True)
    sheet_no: Mapped[int] = mapped_column(Integer, default=1)
    uploaded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Élève et groupe choisis par l'enseignant (nom écrit à la main sur la feuille).
    student_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    exam_session_id: Mapped[int | None] = mapped_column(ForeignKey("exam_sessions.id"), nullable=True, index=True)
    # {"<question_id>": [option_id, ...]} : lecture automatique, puis réponses retenues (corrigeables).
    detected: Mapped[dict] = mapped_column(JSONB, default=dict)
    answers: Mapped[dict] = mapped_column(JSONB, default=dict)
    # {"<question_id>": "doubtful" | "several"} : questions à vérifier.
    flags: Mapped[dict] = mapped_column(JSONB, default=dict)
    # {"<question_id>": [taux de remplissage par case, dans l'ordre imprimé]}.
    fill: Mapped[dict] = mapped_column(JSONB, default=dict)
    attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("student_exam_attempts.id"), nullable=True, index=True
    )
    validated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    version = relationship("ExamPaperVersion")


class ExamScanImage(Base):
    """Image de la feuille (JPEG gris réduit), à part pour pouvoir la déplacer vers un stockage objet."""

    __tablename__ = "exam_scan_images"

    id: Mapped[int] = mapped_column(primary_key=True)
    sheet_id: Mapped[int] = mapped_column(ForeignKey("exam_scan_sheets.id"), unique=True, index=True)
    content_type: Mapped[str] = mapped_column(String(40), default="image/jpeg")
    content: Mapped[bytes] = mapped_column(LargeBinary)
