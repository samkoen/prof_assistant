from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ExamPaperSet(Base):
    """Tirage de versions papier d'un examen : conservé pour retélécharger et corriger les copies."""

    __tablename__ = "exam_paper_sets"

    id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(ForeignKey("exams.id"), index=True)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version_count: Mapped[int] = mapped_column(Integer)
    seed: Mapped[int] = mapped_column(BigInteger)
    shuffle_questions: Mapped[bool] = mapped_column(Boolean, default=True)
    shuffle_options: Mapped[bool] = mapped_column(Boolean, default=True)
    answer_sheet: Mapped[bool] = mapped_column(Boolean, default=True)
    color: Mapped[bool] = mapped_column(Boolean, default=False)
    # Sens de la feuille de réponses (cases de droite à gauche en hébreu) : le lecteur en a besoin.
    rtl: Mapped[bool] = mapped_column(Boolean, default=True)
    header_snapshot: Mapped[dict] = mapped_column(JSONB, default=dict)
    sheet_layout_version: Mapped[int] = mapped_column(Integer, default=1)
    # Empreinte des questions au moment du tirage : différente ensuite = examen modifié depuis.
    content_hash: Mapped[str] = mapped_column(String(64))

    versions = relationship(
        "ExamPaperVersion", back_populates="paper_set", order_by="ExamPaperVersion.label"
    )


class ExamPaperVersion(Base):
    __tablename__ = "exam_paper_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("exam_paper_sets.id"), index=True)
    label: Mapped[str] = mapped_column(String(2))
    # Ce que contient le QR : court, sans donnée personnelle.
    public_code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    question_order: Mapped[list] = mapped_column(JSONB, default=list)
    # {"<question_id>": [option_id, ...]} dans l'ordre imprimé.
    option_orders: Mapped[dict] = mapped_column(JSONB, default=dict)
    # {"<question_id>": {"correct": [option_id, ...], "points": float, "multiple": bool}} figé au tirage.
    answer_key: Mapped[dict] = mapped_column(JSONB, default=dict)

    paper_set = relationship("ExamPaperSet", back_populates="versions")
