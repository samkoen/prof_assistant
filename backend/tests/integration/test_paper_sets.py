"""Versions papier : tirage enregistré, sujets et corrigés retéléchargeables, alerte si l'examen change."""

import zipfile
from io import BytesIO

import pytest
from pypdf import PdfReader
from sqlalchemy import func, select, text

import app.database as database
from app.models.paper_set import ExamPaperSet, ExamPaperVersion

from tests.integration.conftest import ItEnv
from tests.integration.exam_flow import create_draft_exam, teacher_catalog_and_offering
from tests.integration.http_helpers import json_ok, login, logout
from tests.integration.seed import STUDENT_EMAIL, TEACHER_EMAIL


async def _exam_with_questions(client, count: int = 6) -> tuple[int, list[dict]]:
    catalog_id, offering_id = await teacher_catalog_and_offering(client)
    exam = await create_draft_exam(client, catalog_id, offering_id, title="מבחן גרסאות")
    questions = []
    for k in range(1, count + 1):
        questions.append(
            await json_ok(
                await client.post(
                    f"/api/exams/{exam['id']}/questions",
                    json={
                        "text": f"שאלה {k}: מה הפלט?",
                        "question_type": "single",
                        "points": 2,
                        "options": [
                            {"text": f"תשובה {k}-{j}", "is_correct": j == 0, "order_index": j} for j in range(4)
                        ],
                    },
                )
            )
        )
    await json_ok(
        await client.post(
            f"/api/exams/{exam['id']}/questions",
            json={"text": "הסבירו את התשובה.", "question_type": "open", "points": 8, "options": []},
        )
    )
    return exam["id"], questions


def _pages(data: bytes) -> list[str]:
    return [p.extract_text() or "" for p in PdfReader(BytesIO(data)).pages]


@pytest.mark.asyncio
async def test_four_versions_students_and_answer_keys(it_env: ItEnv):
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    exam_id, _ = await _exam_with_questions(client)

    header = await json_ok(await client.get(f"/api/exams/{exam_id}/pdf-header"))
    assert header["has_qcm"] is True

    created = await json_ok(
        await client.post(f"/api/exams/{exam_id}/paper-sets", json={"version_count": 4, "answer_sheet": True})
    )
    assert [v["label"] for v in created["versions"]] == ["A", "B", "C", "D"]
    assert len({v["public_code"] for v in created["versions"]}) == 4
    assert created["exam_changed"] is False

    merged = await client.get(f"/api/paper-sets/{created['id']}/download", params={"kind": "students"})
    assert merged.status_code == 200 and merged.headers["content-type"] == "application/pdf"
    pages = _pages(merged.content)
    sheets = [p for p in pages if "תשובות" in p or "תובושת" in p]
    assert len(sheets) >= 4, "une feuille de réponses par version"

    archive = await client.get(
        f"/api/paper-sets/{created['id']}/download", params={"kind": "students", "format": "zip"}
    )
    names = sorted(zipfile.ZipFile(BytesIO(archive.content)).namelist())
    assert names == [f"מבחן גרסאות_{label}.pdf" for label in "ABCD"]

    key = await client.get(f"/api/paper-sets/{created['id']}/download", params={"kind": "answer_key"})
    assert len(PdfReader(BytesIO(key.content)).pages) == 4

    teacher = await client.get(f"/api/paper-sets/{created['id']}/download", params={"kind": "teacher"})
    assert teacher.status_code == 200

    again = await client.get(f"/api/paper-sets/{created['id']}/download", params={"kind": "students"})
    assert _pages(again.content) == pages, "même tirage, même sujet"


@pytest.mark.asyncio
async def test_listing_flags_a_changed_exam(it_env: ItEnv):
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    exam_id, questions = await _exam_with_questions(client)
    created = await json_ok(await client.post(f"/api/exams/{exam_id}/paper-sets", json={"version_count": 2}))

    listed = await json_ok(await client.get(f"/api/exams/{exam_id}/paper-sets"))
    assert [s["id"] for s in listed] == [created["id"]] and listed[0]["exam_changed"] is False

    first = questions[0]
    await json_ok(
        await client.patch(
            f"/api/exams/{exam_id}/questions/{first['id']}",
            json={
                "text": "שאלה ששונתה",
                "question_type": "single",
                "points": 2,
                "options": [
                    {"text": o["text"], "is_correct": o["is_correct"], "order_index": o["order_index"]}
                    for o in first["options"]
                ],
            },
        )
    )
    listed = await json_ok(await client.get(f"/api/exams/{exam_id}/paper-sets"))
    assert listed[0]["exam_changed"] is True


@pytest.mark.asyncio
async def test_too_many_identical_versions_and_access(it_env: ItEnv):
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    exam_id, _ = await _exam_with_questions(client, count=1)
    refused = await client.post(
        f"/api/exams/{exam_id}/paper-sets",
        json={"version_count": 8, "shuffle_questions": False, "shuffle_options": False},
    )
    assert refused.status_code == 400
    created = await json_ok(await client.post(f"/api/exams/{exam_id}/paper-sets", json={"version_count": 1}))
    await logout(client)
    await login(client, STUDENT_EMAIL)
    assert (await client.get(f"/api/paper-sets/{created['id']}/download")).status_code == 403
    assert (await client.get(f"/api/exams/{exam_id}/paper-sets")).status_code == 403


@pytest.mark.asyncio
async def test_exam_with_a_paper_set_can_still_be_deleted(it_env: ItEnv):
    client = it_env.client
    await login(client, TEACHER_EMAIL)
    catalog_id, _ = await teacher_catalog_and_offering(client)
    exam = await create_draft_exam(client, catalog_id, title="טיוטה למחיקה")
    await json_ok(
        await client.post(
            f"/api/exams/{exam['id']}/questions",
            json={
                "text": "שאלה",
                "question_type": "single",
                "points": 1,
                "options": [{"text": f"{j}", "is_correct": j == 0, "order_index": j} for j in range(3)],
            },
        )
    )
    await json_ok(await client.post(f"/api/exams/{exam['id']}/paper-sets", json={"version_count": 2}))

    async with database.async_session_maker() as db:
        # SQLite n'applique les clés étrangères que sur demande ; PostgreSQL toujours.
        await db.execute(text("PRAGMA foreign_keys=ON"))
        await db.commit()
    try:
        deleted = await client.delete(f"/api/exams/{exam['id']}")
        assert deleted.status_code in (200, 204), deleted.text
    finally:
        async with database.async_session_maker() as db:
            await db.execute(text("PRAGMA foreign_keys=OFF"))
            await db.commit()
    async with database.async_session_maker() as db:
        assert (await db.scalar(select(func.count()).select_from(ExamPaperSet))) == 0
        assert (await db.scalar(select(func.count()).select_from(ExamPaperVersion))) == 0
