from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class PdfHeaderTemplate(Base):
    """Entête des PDF d'examen d'un enseignant (une par enseignant), reprise d'un examen à l'autre."""

    __tablename__ = "pdf_header_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    teacher_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True, index=True)
    institution_name: Mapped[str] = mapped_column(String(255), default="")
    logo_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    teacher_name: Mapped[str] = mapped_column(String(255), default="")
    instructions: Mapped[str] = mapped_column(Text, default="")
    allowed_material: Mapped[str] = mapped_column(Text, default="")
    # Lignes de la zone élève : {"name": bool, "id_number": bool, "class_name": bool}.
    student_fields: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
