import os
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_PROJECT_DIR = _BACKEND_DIR.parent

_ASYNCPG_STRIP_QUERY = frozenset({"sslmode", "channel_binding"})
_SSL_REQUIRED_MODES = frozenset({"require", "verify-ca", "verify-full", "prefer"})

AiProviderName = Literal["gemini", "opencode"]


def normalize_ai_provider_name(raw: str | None, default: AiProviderName = "gemini") -> AiProviderName:
    text = (raw or "").strip().lower()
    if not text:
        return default
    if text in ("gemini", "google"):
        return "gemini"
    if text in ("opencode", "opencode-go", "opencode_go"):
        return "opencode"
    return default


def _normalize_asyncpg_driver(url: str) -> str:
    """Force le driver asyncpg (évite psycopg2 si l'URL est postgresql://)."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)
    return url


def prepare_database_url(raw: str) -> tuple[str, bool]:
    """Nettoie l'URL pour asyncpg ; sslmode → connect_args ssl (Neon, etc.)."""
    url = _normalize_asyncpg_driver(raw.strip())
    parsed = urlparse(url)
    qs = parse_qs(parsed.query, keep_blank_values=True)

    ssl_required = False
    if "sslmode" in qs:
        mode = (qs["sslmode"][0] or "").lower()
        ssl_required = mode in _SSL_REQUIRED_MODES

    host = (parsed.hostname or "").lower()
    if not ssl_required and host.endswith(".neon.tech"):
        ssl_required = True

    for key in _ASYNCPG_STRIP_QUERY:
        qs.pop(key, None)

    flat_qs = {k: v[0] if len(v) == 1 else v for k, v in qs.items()}
    query = urlencode(flat_qs) if flat_qs else ""
    cleaned = urlunparse(parsed._replace(query=query))
    return cleaned, ssl_required


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(_BACKEND_DIR / ".env", _PROJECT_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/assistant_ai"
    database_ssl: bool = False
    secret_key: str = "dev-secret-change-in-production"
    cookie_secure: bool = False
    cookie_domain: str | None = None
    frontend_url: str = "http://localhost:5173"
    app_name: str = "Assistant AI"
    environment: str = "development"
    log_level: str = "INFO"
    sql_echo: bool = False

    brevo_api_key: str = ""
    brevo_sender_email: str = ""
    brevo_sender_name: str = ""
    brevo_use_simulation: bool = True
    brevo_sandbox_recipient: str = ""
    email_verify_expire_hours: int = 48
    password_reset_expire_hours: int = 2

    access_token_expire_days_student: int = 7
    access_token_expire_days_staff: int = 30
    password_min_length: int = 6
    warning_minutes_default: int = 10

    # Fournisseur AI : gemini | opencode (défaut si _STUDENT / _TEACHER absents)
    ai_provider: AiProviderName = "gemini"
    ai_provider_student: str = ""
    ai_provider_teacher: str = ""

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_model_teacher: str = ""
    gemini_model_student: str = "gemini-2.5-flash-lite"
    gemini_temperature: float = 0.3
    gemini_max_output_tokens: int = 2048
    # Plafond seulement : reproduire un examen entier (texte + solutions) dépasse 8192 tokens.
    gemini_generation_max_output_tokens: int = 32768
    gemini_thinking_budget: int = 0
    # Double vérification des réponses générées (résolution indépendante, sans voir la clé).
    answer_check_enabled: bool = True
    answer_check_thinking_budget: int = 4096
    answer_check_code_execution: bool = True
    answer_check_max_output_tokens: int = 16384
    # Tuteur IA élève : un crédit élève par question discutée, puis messages inclus jusqu'aux plafonds.
    ai_tutor_enabled: bool = True
    ai_tutor_max_messages_per_question: int = 10
    ai_tutor_max_messages_per_exam: int = 60
    ai_tutor_max_message_chars: int = 1000
    gemini_timeout_seconds: float = 45.0
    gemini_generation_timeout_seconds: float = 120.0
    gemini_fallback_models: str = "gemini-2.5-flash"
    gemini_generation_fallback_models: str = "gemini-2.5-flash-lite"
    gemini_retry_count: int = 2
    gemini_retry_delay_seconds: float = 2.0

    gemini_sources_dir: str = "data/gemini_sources"
    gemini_source_max_file_bytes: int = 15 * 1024 * 1024
    gemini_source_max_chars_per_file: int = 80_000
    gemini_source_max_total_chars: int = 120_000
    gemini_source_max_files_per_exam: int = 5
    # Budget de fichiers envoyés tels quels (inlineData) : la requête Gemini est limitée à ~20 Mo en base64.
    gemini_inline_max_total_bytes: int = 14 * 1024 * 1024

    opencode_server_url: str = ""
    opencode_server_username: str = "opencode"
    opencode_server_password: str = ""
    opencode_provider_id: str = "opencode-go"
    # Cloud OpenCode (Vercel) — API compatible OpenAI ; prioritaire si OPENCODE_API_KEY est défini.
    opencode_api_key: str = ""
    opencode_api_base_url: str = "https://opencode.ai/zen/go/v1"
    # deepseek-v4-flash exige un opt-in « China hosting » (403 RegionError).
    opencode_model_id: str = "mimo-v2.5"
    opencode_fallback_models: str = "mimo-v2.5,glm-5.1,hy3"
    # "plan" lance une phase de planification OpenCode — trop lent pour du QCM texte seul.
    opencode_agent: str = "build"
    opencode_session_title: str = "exam-ai-explanation"
    opencode_generation_session_title: str = "exam-ai-generation"
    opencode_timeout_seconds: float = 240.0
    opencode_retry_count: int = 2
    opencode_retry_delay_seconds: float = 2.0

    question_images_dir: str = "data/question_images"
    question_image_max_bytes: int = 5 * 1024 * 1024

    payme_seller_id: str = ""
    payme_api_key: str = ""
    payme_webhook_secret: str = ""
    payme_sandbox: bool = True
    payme_public_base_url: str = ""

    def sqlalchemy_echo(self) -> bool | str:
        """echo SQLAlchemy : True (INFO) ou 'debug' si LOG_LEVEL=DEBUG."""
        if not self.sql_echo:
            return False
        if self.log_level.strip().upper() == "DEBUG":
            return "debug"
        return True

    def ai_provider_for(self, *, for_generation: bool) -> AiProviderName:
        """Prof (génération) vs élève (explications). Retombe sur ai_provider."""
        base = self.ai_provider
        override = self.ai_provider_teacher if for_generation else self.ai_provider_student
        if (override or "").strip():
            return normalize_ai_provider_name(override, base)
        return base

    def gemini_primary_model(self, *, for_generation: bool) -> str:
        """Prof : Flash. Élève : Flash-Lite (sauf override)."""
        override = self.gemini_model_teacher if for_generation else self.gemini_model_student
        chosen = (override or "").strip() or (self.gemini_model or "").strip()
        return chosen or "gemini-2.5-flash"

    @model_validator(mode="after")
    def apply_vercel_storage_defaults(self) -> "Settings":
        """Vercel serverless : FS éphémère, seul /tmp est inscriptible."""
        if os.getenv("VERCEL") and self.gemini_sources_dir == "data/gemini_sources":
            object.__setattr__(self, "gemini_sources_dir", "/tmp/gemini_sources")
        if os.getenv("VERCEL") and self.question_images_dir == "data/question_images":
            object.__setattr__(self, "question_images_dir", "/tmp/question_images")
        return self

    @model_validator(mode="after")
    def normalize_ai_providers(self) -> "Settings":
        object.__setattr__(
            self,
            "ai_provider",
            normalize_ai_provider_name(self.ai_provider, "gemini"),
        )
        teacher = (self.ai_provider_teacher or "").strip()
        student = (self.ai_provider_student or "").strip()
        object.__setattr__(
            self,
            "ai_provider_teacher",
            normalize_ai_provider_name(teacher, self.ai_provider) if teacher else "",
        )
        object.__setattr__(
            self,
            "ai_provider_student",
            normalize_ai_provider_name(student, self.ai_provider) if student else "",
        )
        return self

    @model_validator(mode="after")
    def resolve_gemini_api_key(self) -> "Settings":
        if (self.gemini_api_key or "").strip():
            return self
        for env_name in (
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "GOOGLE_GENERATIVE_AI_API_KEY",
        ):
            alt = (os.getenv(env_name) or "").strip()
            if alt:
                object.__setattr__(self, "gemini_api_key", alt)
                return self
        return self

    @model_validator(mode="before")
    @classmethod
    def normalize_database_connection(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        raw = data.get("database_url")
        if raw is None:
            return data
        url, ssl = prepare_database_url(str(raw))
        data["database_url"] = url
        data["database_ssl"] = ssl
        return data


settings = Settings()
