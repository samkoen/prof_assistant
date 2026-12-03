"""Feuilles de réponses scannées : lecture envoyée par le navigateur, revue, validation, points."""

from datetime import datetime

from pydantic import BaseModel, Field


class ScanMark(BaseModel):
    """Taux de remplissage de chaque case d'une ligne, dans l'ordre imprimé (0 à 1)."""

    fill: list[float] = Field(default_factory=list, max_length=9)
    ring: list[float] = Field(default_factory=list, max_length=9)


class ScanUploadData(BaseModel):
    public_code: str = Field(min_length=4, max_length=16)
    sheet_no: int = Field(default=1, ge=1, le=20)
    marks: dict[str, ScanMark] = Field(default_factory=dict)


class ScanSheetUpdate(BaseModel):
    """`answers` : réponses corrigées ou confirmées ; `student_id` + `exam_session_id` : l'élève."""

    answers: dict[str, list[int]] | None = None
    student_id: int | None = None
    exam_session_id: int | None = None


class ScanSheetResponse(BaseModel):
    id: int
    exam_id: int
    version_id: int
    version_label: str
    public_code: str
    sheet_no: int
    created_at: datetime
    status: str  # review | student | ready | validated
    student_id: int | None
    exam_session_id: int | None
    detected: dict[str, list[int]]
    answers: dict[str, list[int]]
    flags: dict[str, str]
    fill: dict[str, dict]
    attempt_id: int | None
    validated_at: datetime | None
    image_url: str


class ScanStudent(BaseModel):
    id: int
    name: str
    student_number: str | None = None


class ScanSessionStudents(BaseModel):
    session_id: int
    label: str
    grading_locked: bool
    students: list[ScanStudent]


class OpenQuestionInfo(BaseModel):
    id: int
    text: str
    points: float


class PaperGradeRow(BaseModel):
    attempt_id: int
    student_id: int
    student_name: str
    exam_session_id: int
    score: float | None
    max_score: float | None
    open_scores: dict[str, float]


class PaperGradesResponse(BaseModel):
    open_questions: list[OpenQuestionInfo]
    rows: list[PaperGradeRow]


class OpenScoresBody(BaseModel):
    """{question_id: points} ; null efface la note de la question."""

    scores: dict[int, float | None]
