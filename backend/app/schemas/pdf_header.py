"""Entête des PDF d'examen : modèle de l'enseignant, champs propres à un examen, options d'export."""

from pydantic import BaseModel, Field


class PdfStudentFields(BaseModel):
    """Lignes à remplir par l'élève sur la page 1."""

    name: bool = True
    id_number: bool = True
    class_name: bool = False


class PdfHeaderTemplateBody(BaseModel):
    institution_name: str = Field(default="", max_length=255)
    teacher_name: str = Field(default="", max_length=255)
    instructions: str = Field(default="", max_length=4000)
    allowed_material: str = Field(default="", max_length=2000)
    student_fields: PdfStudentFields = Field(default_factory=PdfStudentFields)


class PdfHeaderTemplateResponse(PdfHeaderTemplateBody):
    logo_url: str | None = None


class PdfHeaderFields(PdfHeaderTemplateBody):
    """Entête complète d'un PDF : champs du modèle et champs de l'examen."""

    title: str = Field(min_length=1, max_length=255)
    course_name: str = Field(default="", max_length=255)
    class_name: str = Field(default="", max_length=255)
    exam_date: str = Field(default="", max_length=40)
    duration_minutes: int | None = Field(default=None, ge=0, le=1440)
    show_total_points: bool = True
    show_logo: bool = True


class PdfHeaderOverrides(BaseModel):
    """Champs modifiés pour un examen ; un champ absent reprend le modèle ou l'examen."""

    institution_name: str | None = Field(default=None, max_length=255)
    teacher_name: str | None = Field(default=None, max_length=255)
    instructions: str | None = Field(default=None, max_length=4000)
    allowed_material: str | None = Field(default=None, max_length=2000)
    student_fields: PdfStudentFields | None = None
    title: str | None = Field(default=None, min_length=1, max_length=255)
    course_name: str | None = Field(default=None, max_length=255)
    class_name: str | None = Field(default=None, max_length=255)
    exam_date: str | None = Field(default=None, max_length=40)
    duration_minutes: int | None = Field(default=None, ge=0, le=1440)
    show_total_points: bool | None = None
    show_logo: bool | None = None


class ExamPdfHeaderResponse(BaseModel):
    """`defaults` : entête sans modification propre à l'examen ; `overrides` : ce qui a été changé."""

    template: PdfHeaderTemplateResponse
    defaults: PdfHeaderFields
    overrides: PdfHeaderOverrides
    logo_url: str | None = None


class ExamPdfExportBody(BaseModel):
    include_answers: bool = False
    color: bool = False
    # Absent : entête enregistrée (modèle + champs de l'examen).
    header: PdfHeaderFields | None = None
