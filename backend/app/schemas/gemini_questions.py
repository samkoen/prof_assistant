from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.models.enums import QuestionType
from app.schemas.exam import QuestionsImportRequest

GeminiSeriesLevel = Literal["easy", "medium", "hard"]
GeminiSeriesLanguage = Literal["he", "fr", "en", "ru"]


class GeminiSeriesInput(BaseModel):
    instructions: str = Field(min_length=1, max_length=4000)
    question_count: int = Field(ge=1, le=50)
    level: GeminiSeriesLevel
    question_types: list[QuestionType] = Field(min_length=1, max_length=4)
    language: GeminiSeriesLanguage = "he"

    @field_validator("question_types", mode="before")
    @classmethod
    def _legacy_true_false(cls, value: object) -> object:
        """Ancien type vrai/faux (séries enregistrées dans initial_params) : relu en choix unique."""
        if not isinstance(value, list):
            return value
        mapped = ["single" if t == "true_false" else t for t in value]
        return list(dict.fromkeys(mapped))


class GeminiGenerateQuestionsRequest(BaseModel):
    series: list[GeminiSeriesInput] = Field(min_length=1, max_length=20)


class GeminiGenerateQuestionsResponse(BaseModel):
    raw_text: str


class GeminiSourceResponse(BaseModel):
    id: int
    exam_id: int
    source_type: str
    original_filename: str
    char_count: int
    use_as_style: bool
    use_as_content: bool
    created_at: str


class GeminiSourceUpdate(BaseModel):
    use_as_style: bool | None = None
    use_as_content: bool | None = None


class GeminiSessionCreateRequest(BaseModel):
    series: list[GeminiSeriesInput] = Field(min_length=1, max_length=20)
    source_ids: list[int] = Field(default_factory=list, max_length=10)
    # Reproduire l'examen du fichier joint tel quel (questions, parties, consignes) au lieu d'en créer.
    reproduce: bool = False


class GeminiSourcePreviewItem(BaseModel):
    id: int
    original_filename: str
    source_type: str
    use_as_style: bool
    use_as_content: bool
    text_preview: str = Field(max_length=520)


class GeminiGenerationPreviewRequest(BaseModel):
    series: list[GeminiSeriesInput] = Field(min_length=1, max_length=20)
    source_ids: list[int] = Field(default_factory=list, max_length=10)
    reproduce: bool = False


class GeminiGenerationPreviewResponse(BaseModel):
    instructions: list[str]
    total_questions: int
    sources: list[GeminiSourcePreviewItem]
    ai_summary: str
    estimated_credits: int = 0
    max_credits: int = 0
    calls_per_credit: int = 1


class GeminiSessionRefineRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class GeminiSessionMessageResponse(BaseModel):
    id: int
    role: str
    content: str
    created_at: str


class GeminiGenerationProgress(BaseModel):
    total_questions: int
    generated_questions: int
    completed_batches: int
    total_batches: int
    complete: bool


class GeminiAnswerCheck(BaseModel):
    """Verdict de la double vérification d'une question à choix (clé = numéro Q du brut)."""

    q_num: int
    status: Literal["verified", "mismatch", "unchecked"]
    generated: list[str] = Field(default_factory=list)
    checked: list[str] = Field(default_factory=list)
    reason: str = ""
    solution: str = ""
    computed: bool = False


class GeminiStructureSection(BaseModel):
    title: str = ""
    instructions: str = ""
    # None = répondre à toutes les questions de la partie ; N = N questions au choix.
    required_count: int | None = None
    q_nums: list[int] = Field(default_factory=list)


class GeminiExamStructure(BaseModel):
    """Structure lue dans l'examen reproduit : consigne générale, parties, plafond, durée."""

    instructions: str = ""
    score_cap: float | None = None
    duration_minutes: int | None = None
    sections: list[GeminiStructureSection] = Field(default_factory=list)


class GeminiSessionResponse(BaseModel):
    id: int
    exam_id: int
    status: str
    raw_text: str | None
    messages: list[GeminiSessionMessageResponse]
    generation_progress: GeminiGenerationProgress | None = None
    generation_warnings: list[str] = Field(default_factory=list)
    answer_checks: list[GeminiAnswerCheck] = Field(default_factory=list)
    reproduce: bool = False
    structure: GeminiExamStructure | None = None


class GeminiSessionAcceptRequest(QuestionsImportRequest):
    # Numéro « Q<n> » de chaque question importée (même ordre) : rattache chaque question à sa partie.
    q_nums: list[int | None] | None = None


class GeminiSessionAcceptResponse(BaseModel):
    imported_count: int


class GeminiParseErrorItem(BaseModel):
    block: int = 0
    message: str = Field(min_length=1, max_length=500)


class GeminiParseErrorReportRequest(BaseModel):
    errors: list[GeminiParseErrorItem] = Field(min_length=1, max_length=50)
