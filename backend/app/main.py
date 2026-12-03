from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.logging_config import configure_logging
from app.spa_static import mount_frontend_spa

configure_logging()
logger = logging.getLogger(__name__)

from app.routers import (
    admin,
    ai_billing_admin,
    ai_explanations,
    ai_prompts,
    ai_tutor,
    auth,
    billing,
    catalog_courses,
    contact,
    courses,
    exam_gemini_generation,
    exam_gemini_sources,
    exam_sections,
    exams,
    notifications,
    open_answers,
    question_media,
    students_router,
    offering_teachers,
    paper_sets,
    scan_sheets,
    pdf_header,
    personal_subjects,
    teacher_shares,
    tasks,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        from app.database import async_session_maker
        from app.services.ai_prompt_admin import ensure_prompt_catalog

        async with async_session_maker() as db:
            await ensure_prompt_catalog(db)
    except Exception:
        logger.exception("Failed to seed AI prompt catalog")
    yield


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/api")
app.include_router(billing.router, prefix="/api")
app.include_router(contact.router, prefix="/api")
app.include_router(ai_billing_admin.router, prefix="/api")
app.include_router(catalog_courses.router, prefix="/api")
app.include_router(courses.router, prefix="/api")
app.include_router(exams.router, prefix="/api")
app.include_router(exam_sections.router, prefix="/api")
app.include_router(tasks.router, prefix="/api")
app.include_router(exam_gemini_generation.router, prefix="/api")
app.include_router(exam_gemini_sources.router, prefix="/api")
app.include_router(question_media.router, prefix="/api")
app.include_router(ai_explanations.router, prefix="/api")
app.include_router(ai_tutor.router, prefix="/api")
app.include_router(open_answers.router, prefix="/api")
app.include_router(ai_prompts.router, prefix="/api")
app.include_router(admin.router, prefix="/api")
app.include_router(notifications.router, prefix="/api")
app.include_router(students_router.router, prefix="/api")
app.include_router(teacher_shares.router, prefix="/api")
app.include_router(personal_subjects.router, prefix="/api")
app.include_router(offering_teachers.router, prefix="/api")
app.include_router(pdf_header.router, prefix="/api")
app.include_router(paper_sets.router, prefix="/api")
app.include_router(scan_sheets.router, prefix="/api")


@app.get("/api/health")
async def health():
    return {"status": "ok", "app": settings.app_name}


mount_frontend_spa(app)
