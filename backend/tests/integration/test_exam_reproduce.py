"""« Reproduire l'examen du fichier » : questions, parties, « N sur M », consigne et plafond."""

import pytest

from tests.docx_samples import make_docx, paragraph
from tests.integration.conftest import ItEnv
from tests.integration.exam_flow import create_draft_exam, teacher_catalog_and_offering
from tests.integration.http_helpers import json_ok, login
from tests.integration.seed import TEACHER_EMAIL
from tests.test_gemini_exam_structure import RAW

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
SERIES = [{"instructions": "שחזור", "question_count": 1, "level": "medium", "question_types": ["single", "open"]}]


def _mock_model(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    async def fake_generate_text(prompt: str, **kwargs) -> str:
        calls.append({"prompt": prompt, "attachments": kwargs.get("attachments") or []})
        return RAW

    monkeypatch.setattr("app.services.gemini_batch_runner.generate_text", fake_generate_text)
    return calls


async def _upload_exam_file(client, exam_id: int) -> int:
    files = {"file": ("מבחן אמצע.docx", make_docx(paragraph("חלק א'") + paragraph("שאלה 1")), DOCX_MIME)}
    data = {"source_type": "exercises_file"}
    source = await json_ok(await client.post(f"/api/exams/{exam_id}/gemini-sources", files=files, data=data))
    assert source["char_count"] > 0
    return source["id"]


def _import_body(questions: list[tuple[int, str, float]]) -> dict:
    payload = []
    for index, (_num, kind, points) in enumerate(questions):
        options = [] if kind == "open" else [
            {"text": "נכון", "is_correct": True, "order_index": 0},
            {"text": "לא נכון", "is_correct": False, "order_index": 1},
        ]
        payload.append({"text": f"שאלה {index + 1}", "question_type": kind, "order_index": index, "points": points, "options": options})
    return {"questions": payload, "q_nums": [num for num, _kind, _points in questions], "questions_language": "he"}


@pytest.mark.asyncio
async def test_reproduce_exam_from_docx(it_env: ItEnv, monkeypatch):
    client = it_env.client
    calls = _mock_model(monkeypatch)
    await login(client, TEACHER_EMAIL)
    catalog_id, offering_id = await teacher_catalog_and_offering(client)
    exam_id = (await create_draft_exam(client, catalog_id, offering_id, title="מבחן אמצע"))["id"]
    source_id = await _upload_exam_file(client, exam_id)
    request = {"series": SERIES, "source_ids": [source_id], "reproduce": True}

    preview = await json_ok(await client.post(f"/api/exams/{exam_id}/gemini-sessions/preview", json=request))
    assert preview["sources"][0]["original_filename"] == "מבחן אמצע.docx" and calls == []

    session = await json_ok(await client.post(f"/api/exams/{exam_id}/gemini-sessions", json=request))
    assert session["reproduce"] is True and session["generation_progress"]["complete"] is True
    assert session["generation_progress"]["total_questions"] == 4
    assert "SECTION" not in session["raw_text"] and session["raw_text"].count("Q") == 4
    assert [s["required_count"] for s in session["structure"]["sections"]] == [None, 2]
    # Le .docx part en texte brut : envoyé tel quel, Gemini répond « internal error ».
    assert [a.mime_type for a in calls[0]["attachments"]] == ["text/plain"]
    assert "transcription" in calls[0]["prompt"]

    body = _import_body([(1, "open", 60), (2, "single", 7), (3, "single", 7), (4, "single", 7)])
    accepted = await json_ok(await client.post(f"/api/gemini-sessions/{session['id']}/accept", json=body))
    assert accepted["imported_count"] == 4

    exam = await json_ok(await client.get(f"/api/exams/{exam_id}"))
    part_a, part_b = exam["sections"]
    assert (part_a["title"], part_a["required_count"]) == ("חלק א'", None)
    assert (part_b["title"], part_b["required_count"]) == ("חלק ב'", 2)
    assert part_b["instructions"] == "יש לענות על 2 מתוך 3 שאלות."
    assert [q["section_id"] for q in exam["questions"]] == [part_a["id"], part_b["id"], part_b["id"], part_b["id"]]
    assert [q["points"] for q in exam["questions"]] == [60, 7, 7, 7]
    assert exam["score_cap"] == 100 and exam["duration_minutes"] == 90
    assert exam["description"] == "חומר עזר: אסור.\nציון סופי לא יעלה על 100."


@pytest.mark.asyncio
async def test_reproduce_needs_the_exam_file(it_env: ItEnv, monkeypatch):
    client = it_env.client
    _mock_model(monkeypatch)
    await login(client, TEACHER_EMAIL)
    catalog_id, offering_id = await teacher_catalog_and_offering(client)
    exam_id = (await create_draft_exam(client, catalog_id, offering_id))["id"]
    response = await client.post(
        f"/api/exams/{exam_id}/gemini-sessions", json={"series": SERIES, "source_ids": [], "reproduce": True}
    )
    assert response.status_code == 400
